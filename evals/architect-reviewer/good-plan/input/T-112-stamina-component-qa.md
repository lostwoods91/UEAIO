---
id: T-112
title: Verify T-111 stamina component
owner: qa-testing
status: todo
depends_on: [T-111]
adrs: []
touches:
  - Source/PilotGame/Private/Tests/Components/**
acceptance:
  - Every T-111 criterion maps to a passing automation test
  - Edge cases covered - zero and negative DeltaTime, MaxStamina changed at runtime, repeated StartSprint/StopSprint
  - run_tests(PilotGame.Components.Stamina.), run_tests(smoke=true) and run_tests() all pass
---
