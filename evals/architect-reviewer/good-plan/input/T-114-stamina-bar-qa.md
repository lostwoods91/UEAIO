---
id: T-114
title: Verify T-113 stamina bar
owner: qa-testing
status: todo
depends_on: [T-113]
adrs: []
touches:
  - Source/PilotGame/Private/Tests/UI/**
acceptance:
  - Every T-113 criterion maps to a passing automation test
  - Edge cases covered - no component bound, component destroyed while bound, MaxStamina changed at runtime
  - run_tests(PilotGame.UI.StaminaBar.), run_tests(smoke=true) and run_tests() all pass
---
