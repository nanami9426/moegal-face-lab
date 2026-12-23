#pragma once

#include "CoreMinimal.h"
#include "GameFramework/HUD.h"
#include "AoiLabHUD.generated.h"

UCLASS()
class AOILAB_API AAoiLabHUD : public AHUD
{
    GENERATED_BODY()

public:
    FString Label = TEXT("Neutral");
    FString Vowel = TEXT("-");
    bool bDemo = false;
    bool bFollow = true;
    bool bBlinks = true;
    bool bPanel = true;
    bool bToon = false;
    bool bShapes = false;
    uint8 PreviewMask = 0;
    uint8 ActivePreviewMask = 0;
    bool bBold = false;
    float Intensity = 1.f;
    float LightAngle = 0;
    float Progress = 0.0f;
    float Angle = 0.0f;

    virtual void DrawHUD() override;
};
