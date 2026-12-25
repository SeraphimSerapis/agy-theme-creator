# Animation Recipes

Animate only elements that physically emit motion, light, or particles in the scene. Keep motion
loop-clean and restrained.

## Seamless loop rules

- **Frame-based particle periods (`P`):** When a particle's age uses `u = ((f + phase) % P) / P`,
  `P` must divide `N`. Valid divisors are `{12, 16, 24, 32, 48, 96}` for Home WebP (`N = 96` @
  `12 fps` = `8.0s`) and `{12, 16, 24, 36, 48, 72, 144}` for Showcase GIF (`N = 144` @ `16 fps` =
  `9.0s`). Use only the shared divisors `{12, 16, 24, 48}` when one animator renders both `96`- and
  `144`-frame sequences.
- **Normalized sine harmonics (`k`):** Wave terms driven by normalized loop time `t = f / N` in
  `sin(2 * pi * t * k)` close seamlessly at `f = N` for any integer `k`, even when `k` does not
  divide `N` (such as `k = 18` in the small-flame height stretch below, which does not divide `96`).
- **Determinism:** Seed `random.Random(...)` once, render frames `0` through `N - 1` (never `N`),
  and verify that virtual frame `N` matches frame `0`.
- **Pixel-grid snapping:** Snap drawn blobs, particles, and displacements to `2px` increments so
  animation matches the `2x` nearest-neighbor pixel grid.

## Emitter recipes

### Active fire and smoke (explosions, torches, lighters)
- **Flame tongues:** `30-45` circular pixel-block emitters around the fire core using period `16`
  or `24`, rising and shrinking as `u` goes `0 -> 1`, cooling from incandescent yellow-white
  `(255, 246, 185)` to orange `(255, 162, 48)` to crimson `(224, 68, 26)`.
- **Billowing smoke:** `15-20` larger low-alpha dark blobs (`alpha <= 115`) rising into the smoke
  plume with period `48`, expanding slightly as they fade.
- **Small flames (lighters, candles):** Stack 4 tapered pixel blobs above the wick with wind sway
  `sin(2*pi*t*12) + 0.5*sin(2*pi*t*24)` and height stretch `1 + 0.28*sin(2*pi*t*18)`. Pair with a
  soft additive warm glow on nearby hands or faces.

### Mechanical sparks and spinning parts (chainsaws, rotors, machinery)
- **Ballistic spark streaks:** Draw short `2px`-wide angled lines from `(x_prev, y_prev)` to
  `(x_now, y_now)` along `x = ox + vx*u`, `y = oy + vy*u + 0.5*g*u^2` using period `12` or `16`.
  Cool from white-hot to gold to orange along the arc.
- **Moving teeth or rotors:** Cycle `6-8` bright `2x1` shimmer ticks along a blade edge or draw a
  low-alpha alternating rotor blur line so spinning parts read as active.

### Energy and laser blades (plasma swords, lightsabers, portals)
- **Pixel-grid wave wobble:** Precompute a mask strictly inside the blade's bounding strip where
  pixels match bright energy colors (excluding dark sky, hands, and hilts). Shift each scanline
  horizontally by `round(amp * sin(y * 0.20 - 2*pi*t*8))`, snapped to `2px`.
- **Plasma crackle:** Run a 5-segment jagged `2px` lightning polyline climbing up the blade axis
  (period `24`) with a soft colored halo, plus outward plasma sparks (period `16` or `24`).

### Cloth in wind (capes, banners, flags)
- **Tapered wave ripple:** Precompute cloth columns from the anchor point (`taper = 0`) to the
  trailing edge (`taper = 1`). Shift each column vertically by
  `amp * taper * sin(x * 0.055 + 2*pi*t*3)`, snapped to `2px`, so the garment stays locked to the
  character while the trailing edge billows.

### Rain, lightning, and eye flares
- **Two-depth rain:** Draw `35-45` brighter foreground streaks (period `12`) and `50-60` dimmer
  background streaks (period `16`) parallel to the artwork's rain angle. Add `18-24` tiny `3-4`
  frame pixel splashes (period `12` or `16`) along wet ledges.
- **Occasional lightning:** Trigger one double-flicker strike per loop (`t = 0.48..0.58`) combining
  an additive upper-sky blue-white flash, a forked `2px` pixel bolt with a wider soft blue halo,
  and a brief rain brightness boost.
- **Eye flare:** Add a crisp bright slit and localized glow bloom on the character's eyes during
  the strike, decaying smoothly over the next `~0.8s`.
