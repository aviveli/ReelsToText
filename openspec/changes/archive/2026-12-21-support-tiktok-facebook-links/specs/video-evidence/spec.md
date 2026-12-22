# Spec Delta

## MODIFIED Requirements

### Requirement: Explicit public Instagram URL acquisition
The system SHALL accept explicit public Instagram, TikTok, and Facebook video URLs. It MUST NOT use browser sessions, cookies, or login access. It MUST follow at most four share-link redirects. Once it has a supported direct URL, it MUST make one SoClip resolution request without automatic retries. API responses MUST stay within 256 KiB and video downloads within 128 MiB. The SoClip request and download MUST stay within 120 seconds.

#### Scenario: User supplies a supported public URL
- **WHEN** a user supplies a supported public Instagram, TikTok, or Facebook video URL as the `extract` input
- **THEN** the system sends its canonical direct URL to SoClip and retains the downloaded MP4 under the output directory
- **AND** interpretation starts only after the video passes local validation

#### Scenario: User supplies a share link
- **WHEN** a user supplies a supported Instagram, TikTok, or Facebook share link, including `vt.tiktok.com`, Facebook `/share/r/` with `fb_share_wa_redirect=true`, or `fb.watch`
- **THEN** the system follows only bounded HTTPS redirects on the supported platform's share-link flow
- **AND** sends the canonical direct video URL to SoClip
- **AND** stops after four redirects

#### Scenario: User supplies a provenance-only URL
- **WHEN** a user supplies a local video and a source URL only for provenance
- **THEN** the system does not send that URL to SoClip or fetch it

#### Scenario: SoClip returns an unsafe redirect or oversized response
- **WHEN** SoClip or its media host returns a non-HTTPS redirect or exceeds a response limit
- **THEN** acquisition fails, partial downloads are removed, and interpretation does not start

#### Scenario: URL acquisition fails
- **WHEN** a share link cannot resolve, a URL is unsupported or private, or SoClip cannot provide an MP4
- **THEN** the system reports acquisition failure without a successful extraction

### Requirement: Separate optional post-description evidence
The system SHALL retain optional user-supplied UTF-8 descriptions and titles returned by explicit SoClip acquisition as separate untimed evidence. User-supplied files MUST accept an optional BOM and stay within 64 KiB. Each item MUST retain its origin, text, stable identifier, source path/SHA-256 identity, and optional source URL. The system MUST NOT fabricate video timestamps, silently truncate input, or present description text as verified live-post content.

#### Scenario: User-supplied description contains additional information
- **WHEN** a valid description file contains place names or details absent from the video evidence
- **THEN** its text and provenance are collected separately for interpretation
- **AND** its evidence identifier has no fabricated video timestamp

#### Scenario: SoClip returns a post title
- **WHEN** acquisition from a supported URL returns a SoClip title and the user supplies no description file
- **THEN** the title is retained as untimed description evidence with `soclip` origin
- **AND** inspection does not label the title as user-supplied

#### Scenario: User description overrides the provider title
- **WHEN** the user supplies a description file with a supported video URL
- **THEN** the file is retained with `user_supplied` origin instead of the SoClip title

#### Scenario: No description is available
- **WHEN** the user supplies a local video with only a provenance URL and no description file or explicit subtitle-lookup request
- **THEN** description evidence is recorded as absent and video processing can continue
- **AND** the system does not fetch the URL or invent a description

#### Scenario: Supplied description is invalid
- **WHEN** an explicitly supplied description file is unreadable, invalid UTF-8, empty/whitespace-only, or larger than 64 KiB
- **THEN** collection fails explicitly at the description stage before interpretation
- **AND** the system does not silently ignore or truncate the supplied description

#### Scenario: Description contains links
- **WHEN** a supplied description contains URLs
- **THEN** those URLs remain text evidence and do not trigger acquisition requests

### Requirement: Inspectable evidence bundle
The system SHALL retain source identity, duration, collected text, provenance, evidence identifiers, lookup outcomes, routing reasons, and evidence scope. It SHALL retain collected frames and capture provenance. Source URLs MUST remain provenance-only unless the user explicitly supplies a supported video URL for acquisition or requests subtitle lookup.

#### Scenario: Evidence is collected successfully
- **WHEN** evidence collection completes
- **THEN** the retained bundle permits inspection of the collected text and any collected frames without the original video
- **AND** source identity and any supplied source URL remain available

#### Scenario: Both captions and speech are retained
- **WHEN** recognition supplements a subtitle track
- **THEN** both evidence sources, their provenance, and the routing reason remain inspectable
- **AND** captions are not silently replaced by the recognition output

#### Scenario: Supplied description file is no longer available
- **WHEN** a bundle containing a collected post description is inspected after its supplied input file becomes unavailable
- **THEN** the retained description text, identifier, and provenance remain inspectable without reading that input file or fetching its URL
