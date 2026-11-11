#include "{{EditorModule}}StateTreeLibrary.h"

#include "AssetToolsModule.h"
#include "Dom/JsonObject.h"
#include "IAssetTools.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "StateTree.h"
#include "StateTreeCompilerLog.h"
#include "StateTreeEditingSubsystem.h"
#include "StateTreeEditorData.h"
#include "StateTreeFactory.h"
#include "StateTreeSchema.h"
#include "StateTreeState.h"

DEFINE_LOG_CATEGORY_STATIC(LogUEAIOStateTree, Log, All);

// ---------------------------------------------------------------------------------------------- StateTree

UStateTree* U{{EditorModule}}StateTreeLibrary::CreateStateTreeAsset(const FString& PackagePath, const FString& AssetName, UClass* SchemaClass)
{
	const FString ObjectPath = PackagePath / AssetName + TEXT(".") + AssetName;
	if (UStateTree* Existing = LoadObject<UStateTree>(nullptr, *ObjectPath, nullptr, LOAD_NoWarn | LOAD_Quiet))
	{
		return Existing;
	}
	if (!SchemaClass || !SchemaClass->IsChildOf(UStateTreeSchema::StaticClass()))
	{
		UE_LOG(LogUEAIOStateTree, Error, TEXT("CreateStateTreeAsset: SchemaClass must be a UStateTreeSchema subclass"));
		return nullptr;
	}
	UStateTreeFactory* Factory = NewObject<UStateTreeFactory>();
	Factory->SetSchemaClass(SchemaClass);
	IAssetTools& AssetTools = FModuleManager::LoadModuleChecked<FAssetToolsModule>("AssetTools").Get();
	return Cast<UStateTree>(AssetTools.CreateAsset(AssetName, PackagePath, UStateTree::StaticClass(), Factory));
}

namespace UEAIOStateTreeJson
{
	/** Set Name=Value (Unreal text format) on the first of the node struct / instance data that has the property. */
	bool SetNodeProperty(FStateTreeEditorNode& Node, const FString& Name, const FString& Value)
	{
		struct FTarget { const UStruct* Type; void* Memory; };
		TArray<FTarget, TInlineAllocator<3>> Targets;
		if (Node.Node.IsValid()) { Targets.Add({ Node.Node.GetScriptStruct(), Node.Node.GetMutableMemory() }); }
		if (Node.Instance.IsValid()) { Targets.Add({ Node.Instance.GetScriptStruct(), Node.Instance.GetMutableMemory() }); }
		if (Node.InstanceObject) { Targets.Add({ Node.InstanceObject->GetClass(), Node.InstanceObject.Get() }); }
		for (const FTarget& Target : Targets)
		{
			if (FProperty* Prop = FindFProperty<FProperty>(Target.Type, *Name))
			{
				return Prop->ImportText_Direct(*Value, Prop->ContainerPtrToValuePtr<void>(Target.Memory), nullptr, PPF_None) != nullptr;
			}
		}
		return false;
	}

	FString CreateStates(UStateTreeState& Parent, const TArray<TSharedPtr<FJsonValue>>& States, TMap<FName, UStateTreeState*>& ByName)
	{
		for (const TSharedPtr<FJsonValue>& Value : States)
		{
			const TSharedPtr<FJsonObject> Obj = Value->AsObject();
			FString Name;
			if (!Obj.IsValid() || !Obj->TryGetStringField(TEXT("name"), Name) || Name.IsEmpty())
			{
				return TEXT("every state needs a \"name\"");
			}
			if (ByName.Contains(FName(*Name)))
			{
				return FString::Printf(TEXT("duplicate state name '%s'"), *Name);
			}
			UStateTreeState& State = Parent.AddChildState(FName(*Name));
			ByName.Add(FName(*Name), &State);
			const TArray<TSharedPtr<FJsonValue>>* Children = nullptr;
			if (Obj->TryGetArrayField(TEXT("children"), Children))
			{
				const FString Error = CreateStates(State, *Children, ByName);
				if (!Error.IsEmpty()) { return Error; }
			}
		}
		return FString();
	}

	FString FillStates(const TArray<TSharedPtr<FJsonValue>>& States, const TMap<FName, UStateTreeState*>& ByName)
	{
		const UEnum* TriggerEnum = StaticEnum<EStateTreeTransitionTrigger>();
		const UEnum* TypeEnum = StaticEnum<EStateTreeTransitionType>();
		for (const TSharedPtr<FJsonValue>& Value : States)
		{
			const TSharedPtr<FJsonObject> Obj = Value->AsObject();
			const FString Name = Obj->GetStringField(TEXT("name"));
			UStateTreeState& State = *ByName.FindChecked(FName(*Name));

			const TArray<TSharedPtr<FJsonValue>>* Tasks = nullptr;
			if (Obj->TryGetArrayField(TEXT("tasks"), Tasks))
			{
				for (const TSharedPtr<FJsonValue>& TaskValue : *Tasks)
				{
					const TSharedPtr<FJsonObject> Task = TaskValue->AsObject();
					const FString StructPath = Task.IsValid() ? Task->GetStringField(TEXT("struct")) : FString();
					const UScriptStruct* Struct = LoadObject<UScriptStruct>(nullptr, *StructPath);
					if (!Struct)
					{
						return FString::Printf(TEXT("state '%s': task struct not found: %s"), *Name, *StructPath);
					}
					FStateTreeEditorNode& Node = State.Tasks.AddDefaulted_GetRef();
					Node.InitializeAs(&State, Struct);
					const TSharedPtr<FJsonObject>* Props = nullptr;
					if (Task->TryGetObjectField(TEXT("props"), Props))
					{
						for (const TPair<FString, TSharedPtr<FJsonValue>>& Prop : (*Props)->Values)
						{
							if (!SetNodeProperty(Node, Prop.Key, Prop.Value->AsString()))
							{
								return FString::Printf(TEXT("state '%s': can't set %s.%s = '%s'"), *Name, *Struct->GetName(), *Prop.Key, *Prop.Value->AsString());
							}
						}
					}
				}
			}

			const TArray<TSharedPtr<FJsonValue>>* Transitions = nullptr;
			if (Obj->TryGetArrayField(TEXT("transitions"), Transitions))
			{
				for (const TSharedPtr<FJsonValue>& TransitionValue : *Transitions)
				{
					const TSharedPtr<FJsonObject> T = TransitionValue->AsObject();
					const int64 Trigger = TriggerEnum->GetValueByNameString(T->GetStringField(TEXT("trigger")));
					const int64 Type = TypeEnum->GetValueByNameString(T->GetStringField(TEXT("type")));
					if (Trigger == INDEX_NONE || Type == INDEX_NONE)
					{
						return FString::Printf(TEXT("state '%s': bad transition trigger/type"), *Name);
					}
					const UStateTreeState* Target = nullptr;
					FString TargetName;
					if (T->TryGetStringField(TEXT("target"), TargetName))
					{
						UStateTreeState* const* Found = ByName.Find(FName(*TargetName));
						if (!Found)
						{
							return FString::Printf(TEXT("state '%s': unknown transition target '%s'"), *Name, *TargetName);
						}
						Target = *Found;
					}
					State.AddTransition(static_cast<EStateTreeTransitionTrigger>(Trigger), static_cast<EStateTreeTransitionType>(Type), Target);
				}
			}

			const TArray<TSharedPtr<FJsonValue>>* Children = nullptr;
			if (Obj->TryGetArrayField(TEXT("children"), Children))
			{
				const FString Error = FillStates(*Children, ByName);
				if (!Error.IsEmpty()) { return Error; }
			}
		}
		return FString();
	}
}

FString U{{EditorModule}}StateTreeLibrary::BuildStateTreeFromJson(UStateTree* StateTree, const FString& Json)
{
	UStateTreeEditorData* EditorData = StateTree ? Cast<UStateTreeEditorData>(StateTree->EditorData) : nullptr;
	if (!EditorData)
	{
		return TEXT("not a StateTree with editor data");
	}
	TSharedPtr<FJsonObject> Root;
	if (!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Json), Root) || !Root.IsValid())
	{
		return TEXT("invalid JSON");
	}
	const TArray<TSharedPtr<FJsonValue>>* States = nullptr;
	if (!Root->TryGetArrayField(TEXT("states"), States) || States->IsEmpty())
	{
		return TEXT("JSON needs a non-empty \"states\" array");
	}

	StateTree->Modify();
	EditorData->Modify();
	EditorData->SubTrees.Reset();
	UStateTreeState& RootState = EditorData->AddSubTree(FName(TEXT("Root")));

	TMap<FName, UStateTreeState*> ByName;
	ByName.Add(RootState.Name, &RootState);
	FString Error = UEAIOStateTreeJson::CreateStates(RootState, *States, ByName);
	if (Error.IsEmpty())
	{
		Error = UEAIOStateTreeJson::FillStates(*States, ByName);
	}
	if (!Error.IsEmpty())
	{
		return Error;
	}

	FStateTreeCompilerLog Log;
	if (!UStateTreeEditingSubsystem::CompileStateTree(StateTree, Log))
	{
		TArray<FString> Messages;
		for (const TSharedRef<FTokenizedMessage>& Message : Log.ToTokenizedMessages())
		{
			Messages.Add(Message->ToText().ToString());
		}
		return TEXT("compile failed: ") + FString::Join(Messages, TEXT(" | "));
	}
	StateTree->MarkPackageDirty();
	return FString();
}
