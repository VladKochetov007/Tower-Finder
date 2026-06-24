# Council verdict — did we overreach on Jehan's coverage ask? (2026-06-05T09:06:55Z, sha 7e2f4f98)

## Question
Did Claude+Vlad overreach beyond Jehan's narrow request; what does Vlad actually want;
what did he stumble on; read docs himself or define acceptance criteria; ship vs revert.

## Verdict (confidence: high — 4/5 high)
Dominant assumption: plane population (ground truth) and radar detection (sensors) are
separable layers — they got conflated.

### What Vlad actually wants
A FULL, alive nationwide map of planes (every plane = a blue dot, like real US traffic)
with a FEW metros visibly detecting better. He asked for a metric (coverage %); he wants
a picture (alive map). Jehan's first sentence ("every plane = blue dot") is a DENSITY
requirement, ranked highest, misread as a detection-correctness rule.

### What he stumbled on
1. Delegated a metric, not an artifact → agent maximized multinode-coverage% via hub-radial
   (cheapest lever) → concentrated traffic at 5 hubs → emptied the rest. Optimized the proxy,
   killed the product.
2. Layering violation (verified in code): _choose_spawn_pose anchors aircraft to infrastructure
   in BOTH branches (60% to ring cells; 40% _fallback_pose within max_range_km*0.7 of a node).
   Nodes cluster at metros → planes cluster at metros. Lowering frac_metro_traffic alone won't
   fill the map; population must come from a nationwide source independent of sensors.
3. Scope crept past "a FEW areas": big redesign + 5 unrequested display fixes.

### Read docs first? No — own the acceptance criteria.
RICE: "acceptance criteria up front" = 19.2 (do it); "deep-read docs" = 0.6 (skip). Skim the
deep-dive once to learn the knobs separate, then delegate with a pinned INVARIANT:
"World holds a full realistic nationwide plane population (every plane = blue dot) — invariant.
Sensors only change which planes get a fix. Never touch flight generation to boost a coverage
number. 'Better coverage' = a few metros visibly resolve more planes."

### Ship vs revert
- Revert/park the hub-radial traffic concentration (caused the regression; unrequested).
- Keep ring geometry (= Jehan ask #2) + display-bug fixes (correctness) — as a SEPARATE labeled
  PR Jehan can accept/decline, not bundled into deploy.
- Real fix: decouple population from sensors — nationwide plane field (real ADS-B via --metros,
  or national-waypoint spawn independent of nodes).
- Before deploy: 20s async to Jehan + 2 screenshots — does "every plane = blue dot" mean whole
  map populated or just detected planes render?

### Dissent preserved
- Executor: ship minimal revert NOW (RICE 10.8), redesign on a branch as follow-up; don't let
  "preserve good engineering" delay matching the literal ask.
- First Principles: this is the 2nd reverted coverage attempt — durable fix is the delegation
  spec/invariant, not code, or there'll be a third.

Advisors: Red Team, First Principles, Expansionist, Outsider (ER-triage), Executor.
