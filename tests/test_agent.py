import asyncio
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import copilot
import pytest
from copilot import CurrentToolMetadata, ToolInvocation
from copilot._generated.rpc import PermissionDecisionReject

from reels_to_text.agent import (
    AgentError,
    AgentIsolationError,
    AgentSettings,
    controller_session,
)
from reels_to_text.agent_tools import TOOL_DEFINITIONS, RejectedOutcome


@pytest.fixture
def settings(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    return AgentSettings(home=str(home), evidence_mode="text-supported")


@pytest.fixture
def sdk(monkeypatch):
    state = SimpleNamespace(
        clients=[],
        sessions=[],
        options=[],
        client_options=[],
        inherited=None,
        tools=None,
        authenticated=True,
        plugin_update=True,
        early_dispatch=False,
    )

    def factory(**options):
        state.client_options.append(options)
        client = MagicMock()
        client.__aenter__.return_value = client
        client.get_auth_status = AsyncMock(
            return_value=SimpleNamespace(is_authenticated=state.authenticated)
        )

        async def create_session(**options):
            state.options.append(options)
            session = MagicMock()
            session.__aenter__.return_value = session
            session.abort = AsyncMock()
            session.send_and_wait = AsyncMock()
            session.rpc.options.update = AsyncMock(
                return_value=SimpleNamespace(success=state.plugin_update)
            )
            session.rpc.tools.initialize_and_validate = AsyncMock()
            metadata = state.tools
            if metadata is None:
                metadata = [
                    CurrentToolMetadata(
                        name=tool.name,
                        description=tool.description,
                        input_schema=tool.parameters,
                    )
                    for tool in options["tools"]["definitions"]
                ]
            session.rpc.tools.get_current_metadata = AsyncMock(
                return_value=SimpleNamespace(tools=metadata)
            )
            for scope, method, field in [
                ("instructions", "get_sources", "sources"),
                ("mcp", "list_configured", "servers"),
                ("skills", "list", "skills"),
                ("plugins", "list", "plugins"),
                ("agent", "list", "agents"),
            ]:
                setattr(
                    getattr(session.rpc, scope),
                    method,
                    AsyncMock(
                        return_value=SimpleNamespace(
                            **{field: ["unexpected"] if scope == state.inherited else []}
                        )
                    ),
                )
            if state.early_dispatch:
                tool = options["tools"]["definitions"][0]
                await tool.handler(ToolInvocation(tool_name=tool.name, arguments={}))
            state.sessions.append(session)
            return session

        client.create_session = AsyncMock(side_effect=create_session)
        state.clients.append(client)
        return client

    monkeypatch.setattr(copilot, "CopilotClient", factory)
    return state


def test_factory_registers_only_six_tools_and_dispatches_through_host(sdk, settings):
    dispatch = AsyncMock(
        return_value=RejectedOutcome(
            operation_id="operation_" + "a" * 32,
            tool="extract_subtitles",
            reason="invalid_arguments",
        )
    )

    async def exercise():
        async with controller_session(settings, dispatch):
            options = sdk.options[0]
            definitions = options["tools"]["definitions"]
            for tool in definitions:
                assert tool.skip_permission is True
                assert tool.defer == "never"
                assert tool.parameters["additionalProperties"] is False
                assert tool.is_terminal == (tool.name == "interpret_evidence")
            tool = definitions[0]
            result = await tool.handler(ToolInvocation(tool_name=tool.name, arguments={}))
            assert result.result_type == "rejected"
            assert result.skip_large_output_processing is True
            assert options["hooks"]["handlers"]["on_pre_tool_use"]({"toolName": tool.name}, {}) == {
                "permissionDecision": "allow"
            }
        assert not Path(options["working_directory"]).exists()
        result = await definitions[0].handler(
            ToolInvocation(tool_name=definitions[0].name, arguments={})
        )
        assert result.result_type == "denied"

    asyncio.run(exercise())
    dispatch.assert_awaited_once_with("extract_subtitles", {})
    options = sdk.options[0]
    assert options["tools"]["available_tools"] == [item.name for item in TOOL_DEFINITIONS]
    assert options["tools"]["excluded_tools"] == ["builtin:*", "mcp:*"]
    assert options["tools"]["large_output"] == {"enabled": False}
    assert options["enable_config_discovery"] is False
    assert options["config_directory"] == options["working_directory"]
    assert not Path(options["working_directory"]).is_relative_to(Path.cwd())
    assert options["instructions"]["skip_custom_instructions"] is True
    assert options["agents"]["included_builtin_agents"] == []
    assert options["skills"]["enabled"] is False
    assert options["extensions"]["enabled"] is False
    assert options["mcp"] == {
        "servers": {},
        "oauth_token_storage": "in-memory",
        "enable_apps": False,
    }
    assert options["state"]["memory"]["enabled"] is False
    assert options["state"]["enable_cross_session_store"] is False
    assert options["git"]["enable_host_git_operations"] is False
    assert sdk.client_options[0]["plugins"] == {"builtin_directories": []}
    sdk.sessions[0].send_and_wait.assert_not_awaited()
    sdk.sessions[0].__aexit__.assert_awaited_once()


@pytest.mark.parametrize("scope", ["instructions", "mcp", "skills", "plugins", "agent"])
def test_inherited_context_fails_before_evidence_submission(sdk, settings, scope):
    sdk.inherited = scope
    dispatch = AsyncMock()

    async def exercise():
        async with controller_session(settings, dispatch) as session:
            await session.send_and_wait("must not be sent")

    with pytest.raises(AgentIsolationError):
        asyncio.run(exercise())
    sdk.sessions[0].send_and_wait.assert_not_awaited()
    dispatch.assert_not_awaited()


@pytest.mark.parametrize("mutation", ["extra", "missing", "duplicate", "schema", "mcp"])
def test_effective_registry_must_match_names_and_schemas(sdk, settings, mutation):
    metadata = [
        CurrentToolMetadata(
            name=item.name, description=item.description, input_schema=item.parameters_schema()
        )
        for item in TOOL_DEFINITIONS
    ]
    if mutation == "extra":
        metadata.append(CurrentToolMetadata(name="shell", description="unexpected"))
    elif mutation == "missing":
        metadata.pop()
    elif mutation == "duplicate":
        metadata[-1] = deepcopy(metadata[0])
    elif mutation == "schema":
        metadata[0].input_schema = {"type": "object"}
    else:
        metadata[0].mcp_server_name = "unexpected"
    sdk.tools = metadata

    async def exercise():
        async with controller_session(settings, AsyncMock()):
            pytest.fail("Unverified authority must not reach the caller.")

    with pytest.raises(AgentIsolationError):
        asyncio.run(exercise())
    sdk.sessions[0].send_and_wait.assert_not_awaited()


@pytest.mark.parametrize("early", [True, False])
def test_unexpected_dispatch_or_permission_is_denied_and_fails_session(sdk, settings, early):
    sdk.early_dispatch = early
    dispatch = AsyncMock()

    async def exercise():
        async with controller_session(settings, dispatch):
            options = sdk.options[0]
            assert isinstance(options["permissions"]["on_request"](), PermissionDecisionReject)
            hook = options["hooks"]["handlers"]["on_pre_tool_use"]
            assert hook({"toolName": "shell"}, {})["permissionDecision"] == "deny"

    with pytest.raises(AgentIsolationError):
        asyncio.run(exercise())
    dispatch.assert_not_awaited()


def test_no_authentication_or_plugin_disable_does_not_submit(sdk, settings):
    async def exercise():
        async with controller_session(settings, AsyncMock()):
            pytest.fail("Setup failure must not reach the caller.")

    sdk.authenticated = False
    with pytest.raises(AgentError, match="not authenticated"):
        asyncio.run(exercise())
    sdk.authenticated = True
    sdk.plugin_update = False
    with pytest.raises(AgentIsolationError, match="plugins"):
        asyncio.run(exercise())
    sdk.sessions[0].send_and_wait.assert_not_awaited()


def test_dispatch_failure_aborts_controller_instead_of_continuing(sdk, settings):
    dispatch = AsyncMock(side_effect=AgentError("Agent operation deadline exceeded."))

    async def exercise():
        async with controller_session(settings, dispatch):
            tool = sdk.options[0]["tools"]["definitions"][0]
            result = await tool.handler(ToolInvocation(tool_name=tool.name, arguments={}))
            assert result.result_type == "failure"
            assert result.text_result_for_llm == "Agent operation deadline exceeded."
            sdk.sessions[0].abort.assert_awaited_once()

    asyncio.run(exercise())


def test_controller_cancellation_aborts_and_closes_session(sdk, settings):
    async def exercise():
        async with controller_session(settings, AsyncMock()):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(exercise())
    sdk.sessions[0].abort.assert_awaited_once()
    sdk.sessions[0].__aexit__.assert_awaited_once()
