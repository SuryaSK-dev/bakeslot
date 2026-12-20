# Reproduce the Winter Lab comparison

[Back to BakeSlot](../README.md) · [Simulation code](../backend/winter.py) · [Interface](../frontend/src/Winter.tsx)

From the repository root, run this PowerShell example with uv and Python 3.12. It uses the same generated configuration as the [Winter Lab test](../backend/tests/test_winter.py). It prints aggregate counts only.

```powershell
@'
from winter import WinterService

config = dict(Baker=3, Oven=2, Rider=3, seed=24, count=50,
              day="2026-12-24", source="Generated")
run = WinterService().execute(dict(action="create", config=config))
for key in ("baseline", "separate", "merged"):
    plan = run[key]
    print(*(plan[field] for field in
            ("mode", "served", "kept", "delayed", "missed", "delay", "oven")))
'@ | uv run --directory backend python -
```

## Reading the results

- Each row uses the same requests. Scheduled equals on-time plus delayed. Scheduled plus missed equals 50.
- Tray sharing uses 13 shared bake tasks in this run. The model credits 30 minutes per additional order sharing a bake, or 390 minutes. The observed difference in total oven use versus arrival order is 195 minutes because the schedules serve different sets of requests.
- These are heuristic schedules. Changing the seed, demand or staffing can change the ranking.

## What recovery changes

Dense fog adds two 15-minute intervals to each simulated ride. Previewing an incident produces candidate schedules while the active plan stays in place. Approval selects a new active plan for that session. The cloud handler checks the session revision on writes. A simulation approval does not reschedule customer reservations.

Use fictional inputs for demonstrations. Keep credentials, local configuration, database files and booking exports out of commits and screenshots.
