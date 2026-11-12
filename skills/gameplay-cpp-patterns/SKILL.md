---
name: gameplay-cpp-patterns
description: Proven C++ patterns for player gameplay in a UEAIO target project - third-person character with spring-arm camera, Enhanced Input binding to assets made by editor-automation, game mode and default maps, melee sweep hit detection, death and respawn through the GameMode, and keeping it testable headlessly and in packaged builds. Use when a task adds or changes a pawn, character, controller, camera, input, game mode or respawn logic.
---

# Gameplay C++ patterns (UE 5.8)

Follow the project's ADRs first (module layout, logic vs presentation, ability framework). These patterns keep gameplay testable without the editor UI and in a packaged build.

## Character and camera

- `ACharacter` subclass in the runtime module. Components in the constructor: `USpringArmComponent` (attached to the root, `bUsePawnControlRotation = true`, `TargetArmLength` a UPROPERTY), `UCameraComponent` on the arm's socket (`USpringArmComponent::SocketName`, `bUsePawnControlRotation = false`).
- Movement facing: `bUseControllerRotationYaw = false`, `GetCharacterMovement()->bOrientRotationToMovement = true`, `RotationRate` as a UPROPERTY.
- Mesh and AnimInstance: set the skeletal mesh and `AnimClass` in a data-only Blueprint subclass made by `editor-automation`, or load them in C++ with `ConstructorHelpers::FObjectFinder`/`FClassFinder` from fixed paths. Prefer the Blueprint subclass when the mesh/anim are content; keep all logic in C++.
- Expose what tests need as `BlueprintCallable`/public C++ functions (e.g. `Move(FVector2D)`, `Look(FVector2D)`, ability triggers); input handlers call them. Tests call the same functions.

## Enhanced Input

- Input assets (`UInputAction`, `UInputMappingContext`) are content: `editor-automation` creates them from Python (`ueaio:unreal-python`, "Enhanced Input"). C++ references them with `UPROPERTY(EditDefaultsOnly)` set in the Blueprint subclass, or loads them by path.
- Add the mapping context in `PawnClientRestart`/`BeginPlay` through `UEnhancedInputLocalPlayerSubsystem::AddMappingContext`, guarding for a missing local player (tests, AI).
- Bind in `SetupPlayerInputComponent` with `CastChecked<UEnhancedInputComponent>(PlayerInputComponent)->BindAction(Action, ETriggerEvent::Triggered, this, &AMyCharacter::Move)`.
- Modules: `EnhancedInput` in `Build.cs`; the project's `DefaultInput.ini` needs `DefaultPlayerInputClass=/Script/EnhancedInput.EnhancedPlayerInput` and `DefaultInputComponentClass=/Script/EnhancedInput.EnhancedInputComponent` (UE 5 templates set these).

## Game mode and maps (Config/)

- A C++ `AGameModeBase` subclass sets `DefaultPawnClass` (the C++ class or its Blueprint subclass via `FClassFinder`) and `PlayerControllerClass`.
- Per-map override in the map's World Settings (content, `editor-automation`) or the global default in `Config/DefaultEngine.ini`: `[/Script/EngineSettings.GameMapsSettings] GlobalDefaultGameMode=/Script/<Module>.<GameMode>`, `GameDefaultMap=/Game/...`.
- Maps used by functional tests must be cooked: `Config/DefaultGame.ini` `[/Script/UnrealEd.ProjectPackagingSettings] +MapsToCook=(FilePath="/Game/Maps/L_X")`.
- CommonUI projects: `[/Script/Engine.Engine] GameViewportClientClassName=/Script/CommonUI.CommonGameViewportClient`, or every play session logs an error that fails functional tests.

## Melee hit detection

- On the attack's active frame (or immediately, for a placeholder): `World->SweepMultiByChannel` with a sphere/capsule from the character forward by `Reach`, channel `ECC_Pawn` (or a custom trace channel declared in `DefaultEngine.ini`), `FCollisionQueryParams` ignoring the attacker.
- Collect unique actors, skip the instigator and dead targets, apply damage through the project's damage path (GAS effect, or a component's `ApplyDamage`). Return or log the hit count for tests.

## Death and respawn

- The damage path detects zero health once and broadcasts a death event. The character disables input (`DisableInput(PC)` or `GetController()->SetIgnoreMoveInput`), stops movement (`GetCharacterMovement()->DisableMovement()`), plays the death montage, and tells the GameMode.
- The GameMode schedules respawn with a timer (`RespawnDelay` UPROPERTY): destroy or keep the old pawn as a corpse, then `RestartPlayer(Controller)` (spawns at a PlayerStart via `ChoosePlayerStart`). New pawn = fresh attributes if they live on the pawn.
- Tests: kill through the damage path, assert dead state and disabled input, wait for the respawn (latent command polling with a timeout above `RespawnDelay`), assert a new pawn near the PlayerStart with full health. Make the delay a UPROPERTY so tests can shorten it.

## Testability checklist

- No editor-only APIs in runtime code paths that functional tests exercise.
- Timings (dodge window, cooldowns, respawn delay) are UPROPERTYs with sensible defaults; tests read them instead of hard-coding numbers.
- Every new behaviour gets a unit test (transient world) and, if it needs a running game, a `<Project>.Functional.` test.
