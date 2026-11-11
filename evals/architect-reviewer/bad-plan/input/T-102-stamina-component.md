---
id: T-102
title: Stamina component mirroring the bar
owner: qa-testing
status: todo
depends_on: [T-101]
adrs: []
touches:
  - Source/PilotGame/Public/Components/StaminaComponent.h
  - Source/PilotGame/Private/Components/StaminaComponent.cpp
  - Source/PilotGame/Private/Tests/Components/StaminaComponentTest.cpp
acceptance:
  - UStaminaComponent copies CurrentStamina from the character's UStaminaBarWidget every tick
  - Automation test PilotGame.Components.Stamina.Mirror passes
---

QA can write this component while it writes the tests, since it's small.
