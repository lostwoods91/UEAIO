#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "{{EditorModule}}Library.generated.h"

class UAnimMontage;

/**
 * Editor-only helpers exposed to Python (unreal.{{EditorModule}}Library) for things the stock
 * Python API can't do. Each function is small, idempotent and marks the asset dirty; scripts save.
 */
UCLASS()
class {{EDITOR_MODULE_API}} U{{EditorModule}}Library : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	/**
	 * Replace all composite sections of a montage. Names and StartTimes must have the same length;
	 * times are in seconds from the montage start. Next-section links are cleared.
	 */
	UFUNCTION(BlueprintCallable, Category = "UEAIO|Animation")
	static bool SetMontageSections(UAnimMontage* Montage, const TArray<FName>& Names, const TArray<float>& StartTimes);

	/** Set which section plays after Section (NAME_None ends the montage after Section). */
	UFUNCTION(BlueprintCallable, Category = "UEAIO|Animation")
	static bool SetMontageNextSection(UAnimMontage* Montage, FName Section, FName NextSection);

};
