#pragma once

#include "CoreMinimal.h"
#include "Modules/ModuleInterface.h"

/**
 * Editor-only helpers for UEAIO: data validators, commandlets and
 * C++ functions exposed to Python for things the stock API can't do.
 */
class F{{EditorModule}}Module : public IModuleInterface
{
public:
	virtual void StartupModule() override;
	virtual void ShutdownModule() override;
};
