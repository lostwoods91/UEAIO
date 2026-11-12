---
name: gas
description: Gameplay Ability System (GAS) in C++ for a UEAIO target project - AbilitySystemComponent setup, AttributeSets with clamping, GameplayEffects and GameplayAbilities defined as C++ classes (no assets), costs and cooldowns, native gameplay tags, activation from Enhanced Input, invulnerability tags, damage, death at zero health, and automation tests for all of it. Use when a task touches abilities, attributes, effects or gameplay tags.
---

# GAS in C++ (UE 5.8)

Check the project's ADRs first: GAS needs the `GameplayAbilities` plugin (enabled with `enable_plugin` under an accepted ADR) and the modules `GameplayAbilities`, `GameplayTags`, `GameplayTasks` in the runtime module's `Build.cs`. When an API detail isn't below, read the engine header (`Engine/Plugins/Runtime/GameplayAbilities/Source/GameplayAbilities/Public/`) instead of guessing.

## Setup

- **Where the ASC lives:** single-player pawn that respawns as a new actor → ASC on the pawn is simplest (attributes reset with the pawn); state that must survive respawn → ASC on the PlayerState. Record the choice in the ADR.
- The owner implements `IAbilitySystemInterface::GetAbilitySystemComponent()`. Call `InitAbilityActorInfo(Owner, Avatar)` in `PossessedBy` (and `OnRep_PlayerState` if networked). Grant abilities and apply default effects on the authority only, once.
- Single-player: `SetReplicationMode(EGameplayEffectReplicationMode::Minimal)` is fine; don't add replication work nobody tests.

## AttributeSet

```cpp
#define ATTRIBUTE_ACCESSORS(ClassName, PropertyName) \
	GAMEPLAYATTRIBUTE_PROPERTY_GETTER(ClassName, PropertyName) \
	GAMEPLAYATTRIBUTE_VALUE_GETTER(PropertyName) \
	GAMEPLAYATTRIBUTE_VALUE_SETTER(PropertyName) \
	GAMEPLAYATTRIBUTE_VALUE_INITTER(PropertyName)

UPROPERTY(BlueprintReadOnly, Category = "Attributes") FGameplayAttributeData Health;
ATTRIBUTE_ACCESSORS(UMyAttributeSet, Health)
```

- Clamp current values in `PreAttributeChange` (Health to `[0, MaxHealth]`); clamp again and react (death, events) in `PostGameplayEffectExecute`, which runs only for instant/periodic executions.
- When a Max attribute changes, adjust the current value proportionally or clamp it; say which in the task.
- Damage as a **meta attribute** (`IncomingDamage`, not replicated): effects add to it, `PostGameplayEffectExecute` subtracts it from Health (after checks such as invulnerability) and resets it to 0. This keeps one place for damage rules.
- Initialise attributes with an instant GE or `InitHealth(...)` right after creating the set; tests must not depend on constructor defaults by accident.

## Native gameplay tags

```cpp
// .h  (module API so other files/modules can use them)
UE_DECLARE_GAMEPLAY_TAG_EXTERN(TAG_State_Invulnerable)
// .cpp
UE_DEFINE_GAMEPLAY_TAG_COMMENT(TAG_State_Invulnerable, "State.Invulnerable", "Takes no damage");
```

Use tags for state (`State.Dead`, `State.Invulnerable`), ability identity (`Ability.Dodge`), cooldowns (`Cooldown.Dodge`) and SetByCaller keys (`Data.Damage`). Keep them in one header.

## GameplayEffects as C++ classes (no assets)

Configure in the constructor; the CDO is what gets applied (`MakeOutgoingSpec(UMyEffect::StaticClass(), ...)`).

```cpp
UMyDamageEffect::UMyDamageEffect()
{
	DurationPolicy = EGameplayEffectDurationType::Instant;
	FGameplayModifierInfo Mod;
	Mod.Attribute = UMyAttributeSet::GetIncomingDamageAttribute();
	Mod.ModifierOp = EGameplayModOp::Additive;
	FSetByCallerFloat ByCaller; ByCaller.DataTag = TAG_Data_Damage;
	Mod.ModifierMagnitude = FGameplayEffectModifierMagnitude(ByCaller);
	Modifiers.Add(Mod);
}
```

- **Duration / period:** `DurationPolicy = HasDuration; DurationMagnitude = FGameplayEffectModifierMagnitude(FScalableFloat(0.3f));` `Period = 0.1f;` for regen ticks (with `bExecutePeriodicEffectOnApplication` as needed).
- **Granted tags (UE 5.3+ GE components):** in the constructor create the component as a default subobject and add it, don't call `AddComponent` (it uses `NewObject`, not allowed while constructing a CDO):
  ```cpp
  UTargetTagsGameplayEffectComponent* Tags = CreateDefaultSubobject<UTargetTagsGameplayEffectComponent>(TEXT("TargetTags"));
  FInheritedTagContainer Granted; Granted.Added.AddTag(TAG_State_Invulnerable);
  Tags->SetAndApplyTargetTagChanges(Granted);
  GEComponents.Add(Tags);
  ```
  Same pattern for `UAssetTagsGameplayEffectComponent`, `UTargetTagRequirementsGameplayEffectComponent`, `UImmunityGameplayEffectComponent`.
- **Regen after a delay:** an infinite periodic regen effect plus a "regen blocked" tag requirement, or remove/re-apply the regen effect from code when stamina is spent; pick one and test the delay.
- **Cost:** an instant GE with a negative modifier on the resource; set the ability's `CostGameplayEffectClass`. `CommitAbility` fails (and the ability ends) when the cost can't be paid; `CanActivateAbility` checks it first.
- **Cooldown:** a duration GE granting `Cooldown.X`; set `CooldownGameplayEffectClass` and override `GetCooldownTags()` (or put the tag on the GE) so `CheckCooldown` works.

## GameplayAbilities

- Subclass `UGameplayAbility`; set `InstancingPolicy = InstancedPerActor` for abilities with state, tags in the constructor (`SetAssetTags`, `ActivationBlockedTags.AddTag(TAG_State_Dead)`).
- `ActivateAbility`: `if (!CommitAbility(...)) { EndAbility(..., true, true); return; }`, do the work, `EndAbility` when finished (immediately, or from a timer/montage task callback).
- Movement abilities (dodge): `LaunchCharacter` or root-motion tasks; apply the invulnerability GE for the window.
- Melee hit detection: a sphere/capsule sweep in front of the avatar (`SweepMultiByChannel`), dedupe actors, ignore the instigator, apply the damage spec to each target's ASC with `SetSetByCallerMagnitude`.
- Activation from Enhanced Input: bind the input action to a function that calls `ASC->TryActivateAbilityByClass(...)` or by tag. Tests call the same function or `TryActivateAbility*` directly.

## Death at zero health

In `PostGameplayEffectExecute`, when Health reaches 0 and the owner isn't already dead: add `State.Dead` (loose tag or a GE), `CancelAllAbilities()`, broadcast a death event the pawn/GameMode handles (disable input, play death montage, respawn timer). Guard against dying twice.

## Testing GAS (automation tests)

- Unit level (no map): spawn an actor with an ASC in a transient game world (see `ueaio:ue-testing`), `InitAbilityActorInfo`, then apply a GE spec (`ApplyGameplayEffectSpecToSelf`) and assert attribute values; grant an ability (`GiveAbility`), `TryActivateAbilityByClass`, assert tags (`HasMatchingGameplayTag`), cooldown (`GetActiveEffectsTimeRemaining` / tag), cost deducted, refusal when the cost can't be paid.
- Periodic/duration effects: tick the world (`World->Tick(LEVELTICK_All, Delta)`) a fixed number of times instead of waiting real time.
- Functional level (game, packaged): drive the player pawn's ability functions in `<Project>.Functional.` tests and assert on attributes and tags.
