# Spec Delta

## Purpose

Provides a private Telegram interface for submitting supported public video links to the local extraction application and receiving progress and Hebrew recommendations.

## ADDED Requirements

### Requirement: Private access for approved users
The bot SHALL process commands and links only in private chats from senders whose numeric Telegram user IDs are on a local allowlist. It SHALL NOT start polling if the allowlist is missing, empty, or invalid.

#### Scenario: Authorized private chat
- **WHEN** a sender on the allowlist sends a supported command or link in a private chat
- **THEN** the bot processes the request, subject to the active job limit

#### Scenario: Other chat
- **WHEN** a message arrives outside a private chat
- **THEN** the bot ignores the message without starting acquisition or extraction

#### Scenario: Unlisted sender
- **WHEN** a sender who is not on the allowlist sends a message in a private chat
- **THEN** the bot does not start acquisition or extraction
- **AND** it handles the message as an access request

#### Scenario: Operator changes the allowlist while the bot runs
- **WHEN** the operator adds or removes a numeric user ID while the bot is running
- **THEN** the bot applies the change to the next message from that user without a restart

#### Scenario: Allowlist becomes invalid while the bot runs
- **WHEN** the allowlist becomes unreadable, empty, or invalid while the bot is running
- **THEN** the bot rejects all messages until the allowlist is valid again
- **AND** it reports the problem locally without starting acquisition or extraction

#### Scenario: Invalid allowlist
- **WHEN** the bot starts with a missing, empty, or invalid allowlist
- **THEN** the bot reports a local configuration error and does not poll Telegram

### Requirement: Access requests approved in Telegram
The bot SHALL send each new access request to every admin with the requester's Telegram name, username, and numeric ID, and with approve and deny buttons. Only an admin on the allowlist SHALL be able to decide a request.

#### Scenario: New user requests access
- **WHEN** an unlisted user without a pending or denied request messages the bot in a private chat
- **THEN** every admin receives one request message with the requester's name, username, ID, and approve and deny buttons
- **AND** the requester is told that the request was sent

#### Scenario: Admin approves a request
- **WHEN** an admin taps approve
- **THEN** the requester's ID is saved to the allowlist and the requester is told that access is granted
- **AND** every admin's request message shows the decision without buttons

#### Scenario: Admin denies a request
- **WHEN** an admin taps deny
- **THEN** the requester's ID is saved as denied and the requester is told that access was not granted
- **AND** every admin's request message shows the decision without buttons

#### Scenario: Requester sends more messages
- **WHEN** a user with a pending or denied request sends more messages
- **THEN** admins receive no additional notifications

#### Scenario: Non-admin presses a button
- **WHEN** a user who is not an admin on the current allowlist presses an approve or deny button
- **THEN** the bot does not change the allowlist

#### Scenario: No admin is configured
- **WHEN** an unlisted user messages the bot and the allowlist has no admins
- **THEN** the bot logs the requester's name and ID locally with the approval command
- **AND** the requester is told that the request cannot be sent now

### Requirement: Local allowlist management commands
The system SHALL provide local commands to add, remove, and list allowed numeric Telegram user IDs, and to mark an ID as admin. The commands SHALL NOT read, print, or change the bot token.

#### Scenario: Add an admin
- **WHEN** the operator adds an ID with the admin option
- **THEN** the ID is saved as an approved user and an admin

#### Scenario: Approve a denied user locally
- **WHEN** the operator adds an ID that was denied
- **THEN** the ID is approved and is no longer denied

#### Scenario: Add a user
- **WHEN** the operator adds a positive numeric user ID
- **THEN** the ID is saved to the allowlist
- **AND** adding an ID that is already present leaves the allowlist unchanged and reports that

#### Scenario: Remove a user
- **WHEN** the operator removes an ID that is on the allowlist
- **THEN** the ID is removed from the allowlist
- **AND** removing an ID that is not present leaves the allowlist unchanged and reports that

#### Scenario: Invalid ID
- **WHEN** the operator supplies an ID that is not a positive decimal number
- **THEN** the command fails with an error and does not change the allowlist

#### Scenario: List users
- **WHEN** the operator lists the allowlist
- **THEN** the command prints the saved numeric IDs and marks admins

### Requirement: Supported link intake
The bot SHALL accept supported public Instagram, TikTok, and Facebook video links and SHALL NOT acquire unsupported links.

#### Scenario: Supported public video link
- **WHEN** the authorized user sends a supported public video link
- **THEN** the bot acknowledges the request and starts the existing extraction flow

#### Scenario: Unsupported link
- **WHEN** the authorized user sends a link that is not supported
- **THEN** the bot explains that the link is unsupported and does not fetch it

### Requirement: Asynchronous progress and Hebrew result
The bot SHALL keep receiving updates while extraction runs. It SHALL send each job's progress and final Hebrew reply only to the private chat that submitted the job.

#### Scenario: Extraction is running
- **WHEN** an accepted link is being acquired or extracted
- **THEN** the bot reports progress without blocking Telegram update handling

#### Scenario: Extraction succeeds
- **WHEN** extraction produces a Hebrew reply
- **THEN** the bot sends that reply only to the private chat that submitted the link
- **AND** the message uses the reader layout of the saved Markdown reply, with Telegram formatting
- **AND** the message omits evidence identifiers and timestamps, which stay in the retained run files

#### Scenario: Another link arrives while busy
- **WHEN** an approved user sends a link while the bot is processing any user's request
- **THEN** the bot tells the new sender it is busy without sharing the active request's details
- **AND** it does not queue the link

### Requirement: Acquisition and extraction failures
The bot SHALL distinguish acquisition failures from extraction failures and SHALL NOT report either as a successful empty result.

#### Scenario: Link is inaccessible or private
- **WHEN** acquisition fails and the provider does not reliably identify the cause
- **THEN** the bot reports that the video could not be retrieved without claiming it is private
- **AND** it points the user to the local CLI workflow for an already accessible video

#### Scenario: Provider confirms private or login-required content
- **WHEN** the acquisition provider reliably identifies a private or login-required post
- **THEN** the bot explains that it cannot access the post and points the user to the local CLI workflow
- **AND** it does not attempt browser login or cookie-based access

#### Scenario: Extraction fails after acquisition
- **WHEN** video acquisition succeeds but extraction fails
- **THEN** the bot reports an extraction failure without presenting it as no recommendations
- **AND** it does not send raw diagnostics to Telegram

### Requirement: Processing disclosure
The bot SHALL disclose remote processing destinations and keep its Telegram credential out of user-visible messages, ordinary logs, and retained extraction evidence.

#### Scenario: User starts the bot
- **WHEN** the authorized user requests startup help
- **THEN** the bot explains that the video link is sent to SoClip and selected evidence may be sent to Copilot
- **AND** it does not reveal the bot credential

### Requirement: Local long polling
The bot SHALL run as a local application using Telegram long polling without requiring a public webhook endpoint.

#### Scenario: Local bot starts
- **WHEN** the application starts with valid local bot configuration
- **THEN** it receives Telegram updates through long polling without exposing a public inbound endpoint
