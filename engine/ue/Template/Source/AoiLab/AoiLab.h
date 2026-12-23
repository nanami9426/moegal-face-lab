#pragma once
#include "CoreMinimal.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/Pawn.h"
#include "AoiLab.generated.h"

UCLASS()
class AOILAB_API AAoiLabGameMode : public AGameModeBase
{
    GENERATED_BODY()
public:
    AAoiLabGameMode();
};
UCLASS()
class AOILAB_API AAoiLabPawn : public APawn
{
    GENERATED_BODY()
public:
    AAoiLabPawn();
    virtual void BeginPlay() override;
    virtual void Tick(float Dt) override;
    UPROPERTY(VisibleAnywhere) TObjectPtr<class UCameraComponent> Lens;
    UPROPERTY(VisibleAnywhere) TObjectPtr<class USkeletalMeshComponent> Model;
    UPROPERTY(VisibleAnywhere) TObjectPtr<class UAoiFaceComponent> Face;
    UPROPERTY(VisibleAnywhere) TObjectPtr<class UStaticMeshComponent> Stage;
    UPROPERTY(VisibleAnywhere) TObjectPtr<class UDirectionalLightComponent> KeyLight;
    UPROPERTY() TObjectPtr<class UMaterialParameterCollection> ToonLighting;
    void SetMToonGain(float Value);
    float CurrentGain=1.0f;
    UPROPERTY() TObjectPtr<class UMaterialInterface> ToonBody;
    UPROPERTY() TObjectPtr<class UMaterialInterface> ToonFace;
    UFUNCTION(BlueprintCallable, Category="Aoi") void UseMToon(bool Enabled);
    UFUNCTION(BlueprintCallable, Category="Aoi") void SetStudioLight(float Azimuth);
private:
    FVector Focus=FVector::ZeroVector;
    float HeightCm=100.f,FaceScale=1.f;
    bool bToon=false;
    float LightAngle=0;
    void Change(int32 Index,int32 Sound);
    void Orbit();
    void Demo(float T);
    void Test(float Dt);
    float Yaw=0, Pitch=0, Span=34, TimeInDemo=0, Clock=0;
    int32 Mood=-1, Voice=-1, Shot=-1;
    bool bInitializedView=false;
    int32 Warmup=0;
    FString PoseId;
    bool bPose=false;
    bool bMixClip=false,bMixReady=false;
    bool bShow=true,bPlaying=false,bCheck=false,bClip=false;
};
