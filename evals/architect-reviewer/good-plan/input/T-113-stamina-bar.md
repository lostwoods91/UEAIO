---
id: T-113
title: Stamina bar widget
owner: gameplay-cpp
status: todo
depends_on: [T-111]
adrs: [ADR-0010]
touches:
  - Source/PilotGame/Public/UI/StaminaBarWidget.h
  - Source/PilotGame/Private/UI/StaminaBarWidget.cpp
  - Source/PilotGame/Private/Tests/UI/StaminaBarWidgetTest.cpp
acceptance:
  - UStaminaBarWidget (UCommonUserWidget, PILOTGAME_API) builds its tree in C++ in Initialize() (a UProgressBar), and has SetStaminaComponent(UStaminaComponent*) which binds to OnStaminaChanged and unbinds from the previous component
  - The widget holds no stamina state or rules; its progress-bar percent equals the component's GetStaminaPercent() after every change
  - Automation test PilotGame.UI.StaminaBar.* creates the widget and a component on a test actor in an editor world, changes stamina through the component, and checks the bar's percent; rebinding to a second component stops updates from the first
---

Presentation only, per ADR-0010. Built in C++ like the CommonUI spike (ADR-0008).
