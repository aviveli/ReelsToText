# agent-orchestration Specification

## Purpose

Let users explicitly select constrained agent-led evidence gathering while retaining deterministic extraction, inspectable outcomes, and host-controlled safety boundaries.

## Requirements

### Requirement: Explicit agent selection
The system SHALL offer agent extraction separately from existing deterministic commands. Existing command defaults and saved-data meanings MUST remain unchanged. Agent failure MUST NOT silently invoke deterministic extraction or another provider.

#### Scenario: Existing command remains deterministic
- **WHEN** a user invokes an existing extraction or reinterpretation command
- **THEN** no agent controller is started and existing command behavior is preserved

#### Scenario: Agent execution fails
- **WHEN** an explicitly selected agent cannot complete
- **THEN** the command reports agent failure without a successful reply or automatic pipeline/provider switch

### Requirement: Host-controlled intake and scope
The system SHALL validate local input, supplied auxiliary files, settings, and permissions before model execution. Duration MUST be positive, finite, and at most 180 seconds. The host MUST bind the run to authorized inputs and an explicit text-supported or multimodal scope; the agent MUST NOT expand that authority.

#### Scenario: Invalid supplied input
- **WHEN** a supplied video, subtitle file, description, or setting is invalid
- **THEN** the host rejects the run explicitly before contacting a model

#### Scenario: Text-supported agent requests frames
- **WHEN** an agent in text-supported scope requests visual collection
- **THEN** the request is denied without extracting or transmitting frames
- **AND** the denial is retained and visual-only content remains explicitly unanalysed

#### Scenario: An acquisition experiment succeeds
- **WHEN** a separately authorized URL experiment downloads a playable video
- **THEN** production agent intake still requires a validated local video and does not gain URL, cookie, or browser-login authority

### Requirement: Closed tool authority
The agent SHALL have access only to the explicitly registered application tools for its run. Shell, arbitrary file access, external research, downloads, inherited instructions, plugins, skills, agents, and unrelated tools MUST remain unavailable. Runtime verification MUST fail closed if unexpected authority is exposed.

#### Scenario: Evidence contains malicious instructions
- **WHEN** captions, speech, a profile, or a description requests file access, downloads, or command execution
- **THEN** the content grants no permissions and no such action occurs

#### Scenario: Runtime exposes an extra tool
- **WHEN** session verification detects a tool or inherited context outside the configured allowlist
- **THEN** execution stops before evidence is submitted for agent processing

### Requirement: Host-bound external frame execution
An external frame backend SHALL execute only through the existing authorized visual tool under host-bound executable, configuration, local-input, and output identities. It MUST NOT expose a general shell or additional model tools, acquire URLs, load browser sessions, read unrelated sidecars, or invoke speech/OCR/vision providers.

#### Scenario: Frame backend supports broader operations
- **WHEN** the installed backend also offers acquisition, authentication, model services, or an MCP server
- **THEN** those capabilities remain unavailable to the controller and are not activated by local frame collection

#### Scenario: Unrelated subtitle exists beside the supplied video
- **WHEN** the frame backend discovers sidecar files automatically
- **THEN** its input workspace contains only the authorized staged video and no unrelated neighboring files become evidence

#### Scenario: Frame dependency pair is incompatible
- **WHEN** the configured frame executable or media tooling cannot perform the required local operation
- **THEN** preflight reports the incompatibility before a controller model request instead of downloading or switching dependencies automatically

### Requirement: Bounded execution
The system SHALL enforce finite configurable tool-invocation, interpretation-call, per-stage, and whole-run limits outside model instructions. Rejected calls and cache hits MUST count toward the invocation limit. Deadline or budget exhaustion MUST stop new work and terminate outstanding owned work without a success-shaped fallback.

#### Scenario: Agent loops on cached evidence
- **WHEN** repeated requests reach the invocation limit despite reusing cached evidence
- **THEN** the host stops execution and records budget exhaustion

#### Scenario: Deadline expires during local recognition
- **WHEN** the run deadline expires while a transcription worker is active
- **THEN** the owned worker is terminated through bounded cancellation
- **AND** the run retains failure diagnostics and does not start interpretation or success cleanup

#### Scenario: Deadline expires during external frame collection
- **WHEN** a frame operation reaches its stage or remaining whole-run deadline
- **THEN** the host terminates the owned backend and media subprocess tree within bounded shutdown
- **AND** it preserves an explicit failed operation rather than publishing an earlier scene subset without its required anchors

### Requirement: Enforced evidence prerequisites
The system SHALL finish subtitle discovery before authorizing local recognition. Valid supplied evidence MUST NOT be silently omitted. Selected-stage failures MUST remain failures, not absence. Unverified caption quality MUST NOT justify skipping recognition when audio exists; omitted optional evidence MUST have an inspectable scope reason.

#### Scenario: Recognition is requested too early
- **WHEN** the agent requests recognition before subtitle discovery completes
- **THEN** the host denies that request and returns the unmet prerequisite without starting recognition

#### Scenario: Available captions have unknown coverage
- **WHEN** audio exists and caption coverage is unverified
- **THEN** successful finalization requires supplementary recognition and retention of both sources
- **AND** parsing success alone cannot establish complete speech coverage

### Requirement: Validated durable finalization
The host SHALL accept success only from a validated, durably saved interpretation of the finalized attempt-visible evidence, its Hebrew reply, and its Markdown and HTML reader copies. Free-form agent responses MUST NOT replace these outputs. The host MUST preserve earlier attempts and apply existing cleanup rules only after durable success, reporting cleanup errors separately.

#### Scenario: Agent answers without interpretation
- **WHEN** the agent finishes with recommendations but no committed validated interpretation
- **THEN** the run fails explicitly and does not publish those recommendations as the normal reply

#### Scenario: Agent stops after a committed interpretation
- **WHEN** a validated result, Hebrew reply, and reader copies have been durably saved
- **THEN** the host publishes that saved reply and records extraction success independently of later controller shutdown issues
- **AND** only explicitly owned temporary media is eligible for cleanup

#### Scenario: External frame operation staged a video copy
- **WHEN** post-success cleanup processes registered temporary media
- **THEN** only the owned staged copy is eligible for deletion, while supplied video, retained frames, and external provenance remain protected

### Requirement: Inspectable agent trace
The system SHALL retain agent settings, model/profile identity, scope, tool requests and outcomes, cache hits, durations, termination reason, and available usage in the run directory. Records MUST exclude credentials, raw provider diagnostics, and private model reasoning. Retention and remote transmission MUST be disclosed before model execution.

#### Scenario: Model usage is unavailable
- **WHEN** the provider omits tokens or billing information
- **THEN** the trace records those values as unavailable, not zero
- **AND** the command does not claim an exact monetary cost

#### Scenario: Tool argument validation fails
- **WHEN** a tool request contains invalid arguments
- **THEN** the trace records a bounded validation outcome without logging unbounded raw arguments or secrets

#### Scenario: External frame collection completes
- **WHEN** validated external frames are retained
- **THEN** private run metadata records backend executable identity/version, media-tool versions, effective policy, artifact mapping, timings, and coverage warnings
- **AND** raw backend diagnostics and authentication data are not added to model context or ordinary tool traces
