#include "{{EditorModule}}Validators.h"

#include "Components/StaticMeshComponent.h"
#include "Engine/Blueprint.h"
#include "Engine/Level.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "GameFramework/PlayerStart.h"
#include "GameFramework/WorldSettings.h"
#include "Misc/DataValidation.h"

#define LOCTEXT_NAMESPACE "{{EditorModule}}Validators"

namespace
{
	EDataValidationResult Report(UEditorValidatorBase& Validator, UObject* Asset, const TArray<FString>& Errors, const TArray<FString>& Warnings)
	{
		for (const FString& Error : Errors)
		{
			Validator.AssetFails(Asset, FText::FromString(Error));
		}
		for (const FString& Warning : Warnings)
		{
			Validator.AssetWarning(Asset, FText::FromString(Warning));
		}
		if (Errors.IsEmpty())
		{
			Validator.AssetPasses(Asset);
		}
		return Validator.GetValidationResult();
	}
}

void U{{EditorModule}}MapValidator::CheckWorld(const UWorld* World, TArray<FString>& OutErrors, TArray<FString>& OutWarnings)
{
	if (!World || !World->PersistentLevel)
	{
		return;
	}
	const AWorldSettings* Settings = World->PersistentLevel->GetWorldSettings(false);
	const double KillZ = Settings ? Settings->KillZ : -UE_OLD_HALF_WORLD_MAX;
	bool bHasPlayerStart = false;

	for (AActor* Actor : World->PersistentLevel->Actors)
	{
		if (!IsValid(Actor) || Actor->IsA<AWorldSettings>())
		{
			continue;
		}
		const FString Name = Actor->GetActorNameOrLabel();
		bHasPlayerStart |= Actor->IsA<APlayerStart>();

		if (const AStaticMeshActor* MeshActor = Cast<AStaticMeshActor>(Actor))
		{
			const UStaticMeshComponent* Component = MeshActor->GetStaticMeshComponent();
			if (!Component || !Component->GetStaticMesh())
			{
				OutErrors.Add(FString::Printf(TEXT("%s (StaticMeshActor) has no static mesh"), *Name));
			}
		}

		TInlineComponentArray<UStaticMeshComponent*> Components(Actor);
		for (const UStaticMeshComponent* Component : Components)
		{
			if (!Component->GetStaticMesh())
			{
				continue;
			}
			for (int32 Slot = 0; Slot < Component->GetNumMaterials(); ++Slot)
			{
				if (!Component->GetMaterial(Slot))
				{
					OutErrors.Add(FString::Printf(TEXT("%s: material slot %d of %s is empty (renders as the default checkerboard)"),
						*Name, Slot, *Component->GetName()));
				}
			}
		}

		if (Actor->GetRootComponent() && Actor->GetActorLocation().Z < KillZ)
		{
			OutErrors.Add(FString::Printf(TEXT("%s is below KillZ (%.0f < %.0f)"), *Name, Actor->GetActorLocation().Z, KillZ));
		}
	}

	if (!bHasPlayerStart)
	{
		OutWarnings.Add(TEXT("The map has no PlayerStart"));
	}
}

bool U{{EditorModule}}MapValidator::CanValidateAsset_Implementation(const FAssetData& InAssetData, UObject* InObject, FDataValidationContext& InContext) const
{
	return Cast<UWorld>(InObject) != nullptr;
}

EDataValidationResult U{{EditorModule}}MapValidator::ValidateLoadedAsset_Implementation(const FAssetData& InAssetData, UObject* InAsset, FDataValidationContext& Context)
{
	TArray<FString> Errors, Warnings;
	CheckWorld(Cast<UWorld>(InAsset), Errors, Warnings);
	return Report(*this, InAsset, Errors, Warnings);
}

bool U{{EditorModule}}BlueprintValidator::CanValidateAsset_Implementation(const FAssetData& InAssetData, UObject* InObject, FDataValidationContext& InContext) const
{
	return Cast<UBlueprint>(InObject) != nullptr;
}

EDataValidationResult U{{EditorModule}}BlueprintValidator::ValidateLoadedAsset_Implementation(const FAssetData& InAssetData, UObject* InAsset, FDataValidationContext& Context)
{
	const UBlueprint* Blueprint = CastChecked<UBlueprint>(InAsset);
	TArray<FString> Errors;
	if (!Blueprint->ParentClass)
	{
		Errors.Add(FString::Printf(TEXT("%s: the parent class is missing"), *Blueprint->GetName()));
	}
	else if (Blueprint->Status == BS_Error)
	{
		Errors.Add(FString::Printf(TEXT("%s doesn't compile"), *Blueprint->GetName()));
	}
	return Report(*this, InAsset, Errors, {});
}

#undef LOCTEXT_NAMESPACE
