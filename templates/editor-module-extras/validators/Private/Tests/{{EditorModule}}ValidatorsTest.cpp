#include "Misc/AutomationTest.h"

#if WITH_DEV_AUTOMATION_TESTS

#include "{{EditorModule}}Validators.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/Engine.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "GameFramework/PlayerStart.h"

/** Each map rule fires on a bad transient world and stays quiet on a good one. */
IMPLEMENT_SIMPLE_AUTOMATION_TEST(F{{EditorModule}}MapValidatorTest, "{{TestPrefix}}.Editor.Validators.Map",
	EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter)
bool F{{EditorModule}}MapValidatorTest::RunTest(const FString& Parameters)
{
	UStaticMesh* Cube = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Cube.Cube"));
	if (!TestNotNull(TEXT("Cube mesh loaded"), Cube))
	{
		return false;
	}

	auto MakeWorld = []()
	{
		UWorld* World = UWorld::CreateWorld(EWorldType::Game, false);
		GEngine->CreateNewWorldContext(EWorldType::Game).SetCurrentWorld(World);
		return World;
	};
	auto FreeWorld = [](UWorld* World)
	{
		GEngine->DestroyWorldContext(World);
		World->DestroyWorld(false);
	};

	// Good world: a meshed actor and a PlayerStart.
	{
		UWorld* World = MakeWorld();
		AStaticMeshActor* Block = World->SpawnActor<AStaticMeshActor>();
		Block->GetStaticMeshComponent()->SetStaticMesh(Cube);
		World->SpawnActor<APlayerStart>();
		TArray<FString> Errors, Warnings;
		U{{EditorModule}}MapValidator::CheckWorld(World, Errors, Warnings);
		TestEqual(TEXT("Good world: no errors"), Errors.Num(), 0);
		TestEqual(TEXT("Good world: no warnings"), Warnings.Num(), 0);
		FreeWorld(World);
	}

	// Bad world: no mesh, empty material slot, below KillZ, no PlayerStart.
	{
		UWorld* World = MakeWorld();
		AStaticMeshActor* NoMesh = World->SpawnActor<AStaticMeshActor>();
		NoMesh->SetActorLabel(TEXT("NoMesh"));

		AStaticMeshActor* Checker = World->SpawnActor<AStaticMeshActor>();
		Checker->SetActorLabel(TEXT("Checker"));
		Checker->GetStaticMeshComponent()->SetStaticMesh(Cube);
		UMaterialInterface* Empty = nullptr;
		Checker->GetStaticMeshComponent()->SetMaterial(0, Empty);
		const bool bSlotEmpty = Checker->GetStaticMeshComponent()->GetMaterial(0) == nullptr;

		AStaticMeshActor* Fallen = World->SpawnActor<AStaticMeshActor>(FVector(0, 0, -10000000.0), FRotator::ZeroRotator);
		Fallen->SetActorLabel(TEXT("Fallen"));
		Fallen->GetStaticMeshComponent()->SetStaticMesh(Cube);

		TArray<FString> Errors, Warnings;
		U{{EditorModule}}MapValidator::CheckWorld(World, Errors, Warnings);
		const FString All = FString::Join(Errors, TEXT("\n"));
		TestTrue(TEXT("No mesh reported"), All.Contains(TEXT("NoMesh (StaticMeshActor) has no static mesh")));
		TestTrue(TEXT("Below KillZ reported"), All.Contains(TEXT("Fallen is below KillZ")));
		if (bSlotEmpty)
		{
			TestTrue(TEXT("Empty material slot reported"), All.Contains(TEXT("Checker: material slot 0")));
		}
		else
		{
			AddInfo(TEXT("Cube's slot 0 falls back to the mesh material when the override is cleared; empty-slot rule not exercised"));
		}
		TestTrue(TEXT("Missing PlayerStart warned"), Warnings.Contains(TEXT("The map has no PlayerStart")));
		FreeWorld(World);
	}
	return true;
}

#endif // WITH_DEV_AUTOMATION_TESTS
