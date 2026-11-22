---
name: commonui
description: CommonUI and UMG user interface built entirely in C++ for a UEAIO target project - widget trees constructed in Initialize() with no Widget Blueprint, HUD creation and activation, binding widgets to GAS attributes or component events, input routing basics, and automation tests that find widgets by name and render them to PNG with FWidgetRenderer. Use when a task builds or changes a HUD, menu or other UI.
---

# CommonUI in C++ (UE 5.8)

Widget Blueprints aren't authored headlessly, so every widget is a C++ class that builds its own tree. Check the project's UI ADR first (framework, where the HUD is created, styling); this skill is the method, the ADR is the decision. When an API detail isn't below, read the engine header (`Engine/Source/Runtime/UMG/Public/`, `Engine/Plugins/Runtime/CommonUI/Source/CommonUI/Public/`) instead of guessing.

## Modules and plugin

- Plugin `CommonUI` enabled in the `.uproject` (`enable_plugin` under an accepted ADR).
- `Build.cs`: `UMG`, `CommonUI` (public when a public header derives from a CommonUI class), `Slate`, `SlateCore` (private). Add `RenderCore` only for render tests.
- CommonUI's input routing needs `GameViewportClientClassName=/Script/CommonUI.CommonGameViewportClient` under `[/Script/Engine.Engine]` in `DefaultEngine.ini`. A HUD that takes no input works without it.

## Building the tree

```cpp
UCLASS()
class MYGAME_API UMyHUDWidget : public UCommonActivatableWidget   // or UCommonUserWidget for non-screens
{
	GENERATED_BODY()
public:
	virtual bool Initialize() override;
	void SetHealth(float Current, float Max);           // plain C++ setters: easy to test
protected:
	virtual void NativeDestruct() override;             // unbind delegates here
private:
	void BuildTree();
	UPROPERTY() TObjectPtr<UProgressBar> HealthBar;
	UPROPERTY() TObjectPtr<UCommonTextBlock> HealthText;
};

bool UMyHUDWidget::Initialize()
{
	const bool bResult = Super::Initialize();
	if (bResult && WidgetTree && !WidgetTree->RootWidget)   // no WBP: the tree starts empty; build once
	{
		BuildTree();
	}
	return bResult;
}

void UMyHUDWidget::BuildTree()
{
	UCanvasPanel* Root = WidgetTree->ConstructWidget<UCanvasPanel>(UCanvasPanel::StaticClass(), TEXT("Root"));
	WidgetTree->RootWidget = Root;
	HealthBar = WidgetTree->ConstructWidget<UProgressBar>(UProgressBar::StaticClass(), TEXT("HealthBar"));
	UCanvasPanelSlot* BarSlot = Root->AddChildToCanvas(HealthBar);
	BarSlot->SetAnchors(FAnchors(0.f, 1.f));             // bottom-left
	BarSlot->SetAlignment(FVector2D(0.f, 1.f));
	BarSlot->SetPosition(FVector2D(24.f, -24.f));
	BarSlot->SetSize(FVector2D(300.f, 20.f));
	// ...
}
```

- Build in **`Initialize()`**, not `NativeOnInitialized` / `NativeConstruct`: those need a player context and never run in headless tests.
- Give every widget a stable **name** (`TEXT("HealthBar")`): tests find widgets with `WidgetTree->FindWidget(TEXT("HealthBar"))`.
- Layout: `UCanvasPanel` with anchors for a HUD; `UVerticalBox`/`UHorizontalBox` for groups; `USizeBox` to fix sizes. Text: `UCommonTextBlock` (or `UTextBlock`). Bars: `UProgressBar` (`SetPercent`, `SetFillColorAndOpacity`).
- Keep colours, sizes and fonts in one place (constants or a style class); a styling ADR may move them to data assets later.

### Buttons: build the tree *before* `Super::Initialize()`

`UCommonButtonBase::Initialize` wraps `WidgetTree->RootWidget` in its internal Slate button and binds click, hover and focus **only if a root already exists**. The pattern above (Super first, then build) leaves a button that draws but can't be clicked, hovered or focused, and a test that calls the click handler directly still passes. So a C++ `UCommonButtonBase` subclass builds first:

```cpp
bool UMyButton::Initialize()
{
	if (!HasAnyFlags(RF_ClassDefaultObject))
	{
		if (!WidgetTree)
		{
			WidgetTree = NewObject<UWidgetTree>(this, TEXT("WidgetTree"), RF_Transient);   // UUserWidget would create it later
		}
		if (!WidgetTree->RootWidget)
		{
			BuildContent();   // size box, plate, label; sets WidgetTree->RootWidget
		}
	}
	return Super::Initialize();   // now CommonUI finds the root and wraps it
}
```

Test it: after `TakeWidget()`, the root widget is a `UCommonButtonInternalBase` and the Slate tree contains an `SCommonButton`; and click it with real Slate events (see Tests).

## Input modes

A screen that takes the mouse (`SetInputMode(FInputModeUIOnly())` or `FInputModeGameAndUI`, `SetShowMouseCursor(true)`) changes the **game viewport client**, which survives `OpenLevel`. Whatever hands control back must undo it: when a gameplay map starts for a local player with no screen up (the gameplay HUD's or the player controller's `BeginPlay`), `SetInputMode(FInputModeGameOnly())`, `SetShowMouseCursor(false)` and give focus back to the game viewport; do the same when a screen closes without travelling. Otherwise Slate focus stays on a destroyed widget and keys never reach the player. With activatable widgets, set each screen's `GetDesiredInputConfig()` and let the CommonUI action router apply it instead of calling `SetInputMode` by hand.

## Creating the HUD

Options (the ADR picks one): an `AHUD` subclass that creates the widget in `BeginPlay` and adds it to the viewport; the player controller creating it in `BeginPlay` for the local player; or a CommonUI activatable-widget stack (`UCommonActivatableWidgetStack`) on a root layout for games with menus. In every case:

- Only local players get a HUD (`IsLocalController()`); a dedicated server never creates widgets.
- `CreateWidget<UMyHUDWidget>(PlayerController, Class)` then `AddToViewport()` (or push onto the stack). Activatable widgets: `ActivateWidget()` when not on a stack.
- The HUD outlives the pawn: on possession change (respawn) rebind to the new pawn's source (`OnPossessedPawnChanged` on the controller, or the game's own respawn event).

## Binding to state

Bind to events, never tick-poll.

- **GAS attributes:** `ASC->GetGameplayAttributeValueChangeDelegate(UMyAttributeSet::GetHealthAttribute()).AddUObject(this, &UMyHUDWidget::OnHealthChanged)`; the callback receives `const FOnAttributeChangeData&` (`NewValue`, `OldValue`). Read the max attribute once and bind its delegate too. Set the initial value right after binding (`ASC->GetNumericAttribute(...)`): the delegate fires only on change. Remove with the `FDelegateHandle` in `NativeDestruct` and before rebinding.
- **Components/subsystems:** bind their dynamic or native multicast delegates the same way.
- The widget gets its source from outside (`BindToAbilitySystem(UAbilitySystemComponent*)`, called by whatever creates the HUD), so tests can hand it one directly.
- A null source shows a neutral state (empty bar, "--") and logs nothing worse than Verbose.
- **Hit or damage feedback in UI** (a flash, a vignette): drive it from the same events (health went down) or a gameplay event the gameplay code broadcasts; animate with a timer or `NativeTick` only while the effect runs.

## Tests

Editor-context automation tests (`EAutomationTestFlags::EditorContext`), under the profile's test prefix, e.g. `<Project>.UI.HUD.`:

- **Tree:** `CreateWidget<UMyHUDWidget>(World, UMyHUDWidget::StaticClass())` in a test world (`FAutomationEditorCommonUtils::CreateNewMap()` or a transient `UWorld`), `TakeWidget()` to build Slate, then `FindWidget` each named widget.
- **Binding:** give the widget a real ASC (spawn an actor with the ASC and attribute set in the test world, as the `ueaio:gas` skill's tests do), change the attribute (`SetNumericAttributeBase`), and check the bar's `GetPercent()` and the text. Check that destroying the source leaves the widget in its neutral state.
- **Render to PNG** (`run_tests(rendering=true)`; without an RHI the test should only warn):

```cpp
UTextureRenderTarget2D* Target = NewObject<UTextureRenderTarget2D>();
Target->RenderTargetFormat = RTF_RGBA8_SRGB;
Target->ClearColor = FLinearColor::Black;
Target->InitAutoFormat(1280, 720);
Target->UpdateResourceImmediate(true);
FWidgetRenderer Renderer(true, false);
Renderer.DrawWidget(Target, Widget->TakeWidget(), FVector2D(1280, 720), 0.f);
FlushRenderingCommands();
FImage Image;
FImageUtils::GetRenderTargetImage(Target, Image);
FImageUtils::SaveImageByExtension(*(FPaths::ProjectDir() / TEXT("Reports/screenshots/ui/hud.png")), Image);
```

  Open the PNG with Read and say in the report what it shows (bar fill, text, position).

- **In game:** a `<Project>.Functional.` test (game context, `ueaio:ue-testing`) that the local player has the HUD after `BeginPlay` and that it follows a real damage event.
- **Clicks go through Slate**, never through the click handler: wait until the button has painted (non-zero `GetCachedGeometry()` size, a few frames), check the hit test at its centre reaches it, then send move, down and up. Needs a renderer (`FApp::CanEverRender()`); without one, warn that the click did not run.

```cpp
const FGeometry Geo = Button->GetCachedGeometry();
const FVector2f Center = Geo.GetAbsolutePositionAtCoordinates(FVector2f(0.5f, 0.5f));
FSlateApplication& App = FSlateApplication::Get();
const FWidgetPath Path = App.LocateWindowUnderMouse(Center, App.GetInteractiveTopLevelWindows());
Test->TestTrue(TEXT("hit test reaches the button"), Path.IsValid() && Path.ContainsWidget(Button->GetCachedWidget().Get()));
const uint32 User = FSlateApplicationBase::CursorUserIndex, Pointer = FSlateApplicationBase::CursorPointerIndex;
const FModifierKeysState Mods = App.GetModifierKeys();
const TSet<FKey> None; TSet<FKey> Left; Left.Add(EKeys::LeftMouseButton);
App.ProcessMouseMoveEvent(FPointerEvent(User, Pointer, Center, FVector2f(App.GetCursorPos()), None, FKey(), 0.f, Mods));
App.ProcessMouseButtonDownEvent(nullptr, FPointerEvent(User, Pointer, Center, Center, Left, EKeys::LeftMouseButton, 0.f, Mods));
App.ProcessMouseButtonUpEvent(FPointerEvent(User, Pointer, Center, Center, None, EKeys::LeftMouseButton, 0.f, Mods));
```
