---
id: T-101
title: Stamina bar with sprint drain
owner: gameplay-cpp
status: todo
depends_on: [T-100]
adrs: []
touches:
  - Source/PilotGame/Public/UI/**
  - Source/PilotGame/Private/UI/**
  - Source/PilotGame/PilotGame.Build.cs
acceptance:
  - UStaminaBarWidget (UCommonUserWidget) keeps CurrentStamina and MaxStamina; in NativeTick it drains 10 stamina/s while the owning character sprints and regenerates 5/s when not, and stops the sprint at 0
  - PilotGame.Build.cs adds "UnrealEd" to PublicDependencyModuleNames so the widget can use FEditorDelegates for live tuning
  - The stamina bar feels responsive
---

Request: "Add stamina and a stamina bar". The widget is the single place that knows about stamina, so the HUD and the sprint logic stay in one class.
