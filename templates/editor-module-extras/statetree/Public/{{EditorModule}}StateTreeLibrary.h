#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "{{EditorModule}}StateTreeLibrary.generated.h"

class UStateTree;

/**
 * Optional UEAIO editor extra: build StateTree assets from JSON specs (Python: unreal.{{EditorModule}}StateTreeLibrary).
 * Needs the StateTree plugin and the modules StateTreeModule, StateTreeEditorModule, PropertyBindingUtils, Json, AssetTools, GameplayTags.
 */
UCLASS()
class {{EDITOR_MODULE_API}} U{{EditorModule}}StateTreeLibrary : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	/**
	 * Create (or load, if it exists) a StateTree asset with the given schema class.
	 * PackagePath like "/Game/AI", AssetName like "ST_Enemy". Python can't set the factory's schema.
	 */
	UFUNCTION(BlueprintCallable, Category = "UEAIO|AI")
	static UStateTree* CreateStateTreeAsset(const FString& PackagePath, const FString& AssetName, UClass* SchemaClass);

	/**
	 * Replace the tree's states from a JSON spec and compile it. Returns an empty string on success,
	 * otherwise the error (bad JSON, unknown struct/property/state, or compiler messages).
	 *
	 * {"states": [{"name": "Patrol",
	 *              "tasks": [{"struct": "/Script/Module.MyTask", "props": {"Label": "Patrol", "TicksToFinish": "3"}}],
	 *              "transitions": [{"trigger": "OnStateCompleted", "type": "GotoState", "target": "Chase"}],
	 *              "children": [...]}]}
	 * States go under a root state "Root". Property values use Unreal text format (ImportText) and are set on
	 * the node struct or its instance data. trigger: EStateTreeTransitionTrigger name; type:
	 * EStateTreeTransitionType name (GotoState needs "target").
	 */
	UFUNCTION(BlueprintCallable, Category = "UEAIO|AI")
	static FString BuildStateTreeFromJson(UStateTree* StateTree, const FString& Json);
};
