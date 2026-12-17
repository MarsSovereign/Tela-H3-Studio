# Multi-segment: in / out points and exporting a range

[中文](./multiseg-in-out.zh-CN.md)

## In / out points: use only the best part of a segment

**What it is for**

An H3 segment is often fine at first and then falls apart in its last second or two: the face warps, the motion freezes, the picture starts to drift. Before, the only fix was to roll the whole segment again and throw away the good part too.

Now you can cut off just the broken tail and keep the rest, and **the next segment continues from where you cut**, so the seam still joins up.

**How to use it**

Under each segment's player there is an "In / out" row:

1. **The ending went wrong (the usual case)**: press "**End back 17 frames**" (about 0.7 s). Not enough? Press it again; each press moves back another 17 frames.
2. **Cut at an exact moment**: drag the player to where it should end and press "**Out = here**".
3. **Drop the opening**: drag to where it should start and press "**In = here**". Only segments that do not continue from the previous one (the first segment, or after a hard cut) can be cut at the start.
4. After a cut, the segment that continues from this one is ticked to run and marked "needs re-run". Generate re-renders only that segment, continuing from your new out point; this one is not rendered again.
5. **Changed your mind**: press "**Clear**" to go back to the whole clip. The next segment switches back to its earlier version on its own, without re-rendering.

The small text next to the buttons shows which part is used, e.g. "Uses 0.04s–2.33s (originally 0.04s–3.04s)".

**Nothing is lost**

- The original clip is always kept whole; only the part the film uses changes, and you can change it back any time.
- The next segment's earlier version stays in its version list, so you can switch back and compare. In effect you branched here: both paths are kept, pick the better one as the main line.

**Why some buttons are grey**

If a segment's start continues the previous segment's frames, it cannot get an in point: cutting there would break the seam. Likewise a segment whose end is locked to the next segment's start (a prepended or bridge segment) cannot get an out point.

## Export a range: export only some segments

**What it is for**: the project has 10 segments and you only want to check how 3–5 join, or send out just the middle part.

**How to use it**: Project ▾ → "**Export a range…**", type `3-5` and only segments 3 to 5 are joined, with seam colour matching and interpolation as usual. A single number, e.g. `4`, exports just segment 4.
