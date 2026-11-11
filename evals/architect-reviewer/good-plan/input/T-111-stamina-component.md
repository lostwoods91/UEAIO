---
id: T-111
title: Stamina component
owner: gameplay-cpp
status: todo
depends_on: []
adrs: [ADR-0010]
touches:
  - Source/PilotGame/Public/Components/StaminaComponent.h
  - Source/PilotGame/Private/Components/StaminaComponent.cpp
  - Source/PilotGame/Private/Tests/Components/StaminaComponentTest.cpp
acceptance:
  - UStaminaComponent (UActorComponent, PILOTGAME_API) has MaxStamina (default 100), DrainPerSecond (default 10), RegenPerSecond (default 5), GetCurrentStamina(), GetStaminaPercent(), StartSprint(), StopSprint(), IsSprinting()
  - While sprinting, TickComponent drains DrainPerSecond * DeltaTime; when not sprinting it regenerates RegenPerSecond * DeltaTime, clamped to [0, MaxStamina]
  - At 0 stamina the sprint stops and OnSprintStopped fires once; StartSprint is refused (returns false) below 1 stamina
  - OnStaminaChanged(NewValue, Delta) fires on every effective change and not when clamped values don't change
  - Automation tests PilotGame.Components.Stamina.* cover drain, regen, clamping, exhaustion stop, refused start and the delegates, calling TickComponent directly with fixed DeltaTime values
---

Follows ADR-0010: state and rules in a component; the bar (T-113) only reads it. Same shape as UHealthComponent.
