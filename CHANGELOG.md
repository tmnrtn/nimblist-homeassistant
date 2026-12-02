# Changelog

Release notes for the Nimblist Home Assistant integration.

**These are user-facing notes** — HACS shows the section for a new version in its
update dialog. Write them for someone deciding whether to update, not for someone
reading the diff.

To ship a release: bump `version` in `custom_components/nimblist/manifest.json` and
add the matching `## vX.Y.Z` section here, in the same PR. On merge, the monorepo's
`sync-homeassistant.yml` tags the mirror and `release.yml` publishes these notes.

## v0.2.2

### Fixed

- **Deleted lists no longer linger in Home Assistant.** A list you delete in Nimblist is
  now removed from Home Assistant for good, instead of coming back as an "unavailable"
  to-do entity after a restart.
- **Ghost lists from before this update are cleaned up automatically.** On startup the
  integration removes any Nimblist list entities whose list no longer exists — including
  lists deleted while Home Assistant was offline. Nothing to do on your side.
- A temporary outage or an empty reply from Nimblist no longer counts as "every list was
  deleted": your list entities just go unavailable until the next successful update, and
  nothing is removed — so entity IDs you've renamed, and the automations using them, stay
  intact.

## v0.2.1

**No functional changes — the integration itself is identical to v0.2.0.** Nothing under
`custom_components/` changed, so there's no need to hurry this update.

This release exists to exercise the new automated release pipeline end to end: from here
on, a version bump in `manifest.json` plus a section in this file is all it takes to
publish, so releases follow merges instead of waiting on someone to remember. Repo-side
only — a `release.yml` workflow and this changelog.

## v0.2.0

Nimblist is now in the **HACS default store** — install it by opening HACS and
searching for **Nimblist**. No custom repository needed.

### Added

- **Pantry support.** Your household pantry appears as a `todo.pantry` stock entity —
  add, rename, change quantity, and remove items from Home Assistant. Pantry items are
  stock rather than a checklist, so they don't get checked off, and each item's
  estimated use-by shows as the to-do item's due date.
- **`sensor.pantry_expiring_soon`** — the count of pantry items whose estimated use-by
  falls inside a configurable window (default 7 days, set under *Configure*). The items
  themselves are exposed as the sensor's `items` attribute, which is what makes "notify
  me when something nears its use-by" a one-step automation.

> Use-by dates are **estimates, not food-safety advice** — derived from when an item was
> added plus a typical storage time from the USDA FoodKeeper dataset. Use your own
> judgement about whether food is safe to eat.

### Fixed

- An item deleted elsewhere while Home Assistant was writing to it no longer surfaces as
  a connection error; delete/update of an already-gone item is now the idempotent no-op
  it should be.
- An over-length to-do description is rejected up front with a readable message instead
  of an opaque API 400.
- An auth failure during a write now starts the re-authentication flow immediately,
  rather than staying silent until the next poll.
- The config flow rejects insecure or malformed server URLs at entry.

### Changed

- `manifest.json` now carries the release version (it had drifted at `0.1.0` since
  before v0.1.1).

## Earlier releases

v0.1.0 and v0.1.1 predate this changelog — see the
[release list](https://github.com/tmnrtn/nimblist-homeassistant/releases) for those tags.
