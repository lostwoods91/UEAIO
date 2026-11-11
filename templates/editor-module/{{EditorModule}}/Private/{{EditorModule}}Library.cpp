#include "{{EditorModule}}Library.h"

#include "Animation/AnimMontage.h"

DEFINE_LOG_CATEGORY_STATIC(Log{{EditorModule}}Library, Log, All);

bool U{{EditorModule}}Library::SetMontageSections(UAnimMontage* Montage, const TArray<FName>& Names, const TArray<float>& StartTimes)
{
	if (!Montage || Names.Num() != StartTimes.Num() || Names.IsEmpty())
	{
		UE_LOG(Log{{EditorModule}}Library, Error, TEXT("SetMontageSections: need a montage and matching, non-empty Names/StartTimes"));
		return false;
	}
	const float Length = Montage->GetPlayLength();
	for (int32 i = 0; i < Names.Num(); ++i)
	{
		if (StartTimes[i] < 0.f || StartTimes[i] > Length || Names[i].IsNone() || Names.Find(Names[i]) != i)
		{
			UE_LOG(Log{{EditorModule}}Library, Error, TEXT("SetMontageSections: bad section %d (%s at %.3f, length %.3f)"),
				i, *Names[i].ToString(), StartTimes[i], Length);
			return false;
		}
	}

	Montage->Modify();
	while (Montage->GetNumSections() > 0)
	{
		Montage->DeleteAnimCompositeSection(0);
	}
	for (int32 i = 0; i < Names.Num(); ++i)
	{
		if (Montage->AddAnimCompositeSection(Names[i], StartTimes[i]) == INDEX_NONE)
		{
			UE_LOG(Log{{EditorModule}}Library, Error, TEXT("SetMontageSections: AddAnimCompositeSection failed for %s"), *Names[i].ToString());
			return false;
		}
	}
	Montage->PostEditChange();
	Montage->MarkPackageDirty();
	return true;
}

bool U{{EditorModule}}Library::SetMontageNextSection(UAnimMontage* Montage, FName Section, FName NextSection)
{
	if (!Montage || Montage->GetSectionIndex(Section) == INDEX_NONE ||
		(!NextSection.IsNone() && Montage->GetSectionIndex(NextSection) == INDEX_NONE))
	{
		UE_LOG(Log{{EditorModule}}Library, Error, TEXT("SetMontageNextSection: unknown section %s -> %s"),
			*Section.ToString(), *NextSection.ToString());
		return false;
	}
	Montage->Modify();
	Montage->GetAnimCompositeSection(Montage->GetSectionIndex(Section)).NextSectionName = NextSection;
	Montage->PostEditChange();
	Montage->MarkPackageDirty();
	return true;
}

