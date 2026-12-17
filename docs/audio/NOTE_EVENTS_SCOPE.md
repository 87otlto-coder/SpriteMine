# Scope: note events from the APU register logs (research step)

Status: scoping only, nothing implemented. Everything the project has is `captured`; this note says what it would take to call something `decoded`.

## What the register log already gives

`spritemine.apu_trace.trace` returns, per game frame, the (register, value) writes the ROM's sound engine makes to $4000-$4017. From it, per channel:

- Pulse 1 / 2 ($4000-$4003, $4004-$4007): duty and volume or envelope ($4000/$4004), sweep ($4001/$4005), timer low ($4002/$4006), timer high plus length counter ($4003/$4007).
- Triangle ($4008-$400B): linear counter, timer.
- Noise ($400C-$400F): volume, period and mode.
- DMC ($4010-$4013): rate, address, length.
- $4015 channel enables.

## Proposed step 1 (captured note list, no claim of musical meaning)

Reduce each channel's register state to segments: a new segment starts at a write to the channel's timer-high register ($4003/$4007/$400B/$400F; the write retriggers the length counter and envelope), and holds the timer value, volume or envelope, duty, and duration in frames until the next retrigger or channel silence. Pitch is derived with the standard NTSC formulas (pulse f = CPU / (16 * (t + 1)), triangle f = CPU / (32 * (t + 1)), CPU = 1,789,773 Hz), reported as a frequency and nearest equal-tempered note with cents error. Output is a JSON list of `{channel, start_frame, frames, timer, volume, duty, hz, nearest_note, cents}` labelled `captured`. Vibrato, pitch slides and sweeps show up as several segments or a changing timer inside one segment; they must be kept as observed, not rounded to notes.

Test: synthetic register streams (known timer to Hz, retrigger detection), plus a replay check: re-apply the segment list to a model APU and compare the register-visible state frame by frame with the original trace (must match for the fields modelled).

## What "decoded" would require (step 2, research, not promised)

A segment list is a description of what was played. It becomes `decoded` only when it is derived from the ROM's music data and agrees with the trace. That needs: the sequence format as implemented in the sound engine (read from the pinned Southbird disassembly, then confirmed against the ROM bytes), a parser that produces channel event lists (note, length, instrument, loop commands) from the ROM at the song's header offset, and a regression that re-synthesises register writes from those events and matches the trace frame for frame for each song. Songs that match are `decoded`; the rest remain `captured`. Licensing: disassembly source is read for understanding only; no code copied.

## Risks

Music is mixed with per-frame engine behaviour (envelopes, vibrato tables, tempo-dependent note lengths), so a note list from registers alone may split or merge musical notes. Sound effects take over channels from music (priority), so music traces must come from isolated requests, as now. DMC data and noise are less pitched and may only be reported as observed register values.

## Suggested order

1. Segment extractor and replay check (about a day). 2. Run on all 27 music requests; report segment counts and replay match. 3. Only then decide whether step 2 (ROM sequence parser) is worth starting.
