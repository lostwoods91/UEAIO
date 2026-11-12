#pragma once

#include "CoreMinimal.h"
#include "EditorValidatorBase.h"
#include "{{EditorModule}}Validators.generated.h"

class UWorld;

/**
 * Optional UEAIO editor extra: project data validators, run by ueaio-tools validate_assets and by the
 * editor's own data validation. Needs the DataValidation module (and plugin, enabled by default).
 *
 * Map rules (actors in the persistent level; for World Partition maps only loaded actors are checked):
 * - error: a StaticMeshActor with no static mesh
 * - error: a static mesh component with an empty material slot (renders as the default checkerboard)
 * - error: an actor below the world's KillZ
 * - warning: no PlayerStart
 */
UCLASS()
class {{EDITOR_MODULE_API}} U{{EditorModule}}MapValidator : public UEditorValidatorBase
{
	GENERATED_BODY()

public:
	/** The map rules on any world; used by the validator and by tests on transient worlds. */
	static void CheckWorld(const UWorld* World, TArray<FString>& OutErrors, TArray<FString>& OutWarnings);

protected:
	virtual bool CanValidateAsset_Implementation(const FAssetData& InAssetData, UObject* InObject, FDataValidationContext& InContext) const override;
	virtual EDataValidationResult ValidateLoadedAsset_Implementation(const FAssetData& InAssetData, UObject* InAsset, FDataValidationContext& Context) override;
};

/**
 * Blueprint rules:
 * - error: the parent class is missing (deleted or renamed C++ class)
 * - error: the Blueprint doesn't compile
 */
UCLASS()
class {{EDITOR_MODULE_API}} U{{EditorModule}}BlueprintValidator : public UEditorValidatorBase
{
	GENERATED_BODY()

protected:
	virtual bool CanValidateAsset_Implementation(const FAssetData& InAssetData, UObject* InObject, FDataValidationContext& InContext) const override;
	virtual EDataValidationResult ValidateLoadedAsset_Implementation(const FAssetData& InAssetData, UObject* InAsset, FDataValidationContext& Context) override;
};
