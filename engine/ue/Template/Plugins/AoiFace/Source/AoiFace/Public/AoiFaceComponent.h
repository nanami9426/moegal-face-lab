#pragma once
#include "CoreMinimal.h"
#include "Components/ActorComponent.h"
#include "AoiChannels.h"
#include "AoiFaceComponent.generated.h"

class USkeletalMeshComponent;
class UMaterialInstanceDynamic;

UENUM(BlueprintType)
enum class EAoiExpression : uint8 { Neutral, Joy, Angry, Sad, Surprise, Wink };
UENUM(BlueprintType)
enum class EAoiViseme : uint8 { Rest, A, I, U, E, O };

USTRUCT(BlueprintType)
struct AOIFACE_API FAoiPose
{
    GENERATED_BODY()
    // Eye pairs use character right first, i.e. viewer left when facing the model.
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") FVector2D Blink = FVector2D::ZeroVector;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") FVector2D Brow = FVector2D::ZeroVector;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") FVector2D Gaze = FVector2D::ZeroVector;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") float Tilt = 0;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") float Happy = 0;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") float Jaw = 0;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") float Smile = 0;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") float Round = 0;
};

UCLASS(ClassGroup=(Animation), meta=(BlueprintSpawnableComponent))
class AOIFACE_API UAoiFaceComponent : public UActorComponent
{
    GENERATED_BODY()
public:
    UAoiFaceComponent();
    // Scales expression presets only. Manual poses, camera tracking, speech
    // and explicit blinks retain their own independent weights.
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi|Expression", meta=(ClampMin="0.0",ClampMax="1.0",UIMin="0.0",UIMax="1.0"))
    float ExpressionIntensity = 1.f;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi|Expression", meta=(EditCondition="!bMorphDriven"))
    bool bBoldExpressions = false;
    UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Transient, Category="Aoi|Expression")
    bool bMorphDriven = false;
    UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Transient, Category="Aoi|Expression")
    bool bRegionalMix = false;
    // Used by the frame-locked capture path with normal component tick disabled.
    void AdvanceFace(float Dt);
    UFUNCTION(BlueprintCallable, Category="Aoi|Expression") void SetExpressionIntensity(float Intensity);
    // Additional geometry only. Tongue automatically opens the jaw.
    // Negative IrisScale shrinks the iris, positive values enlarge it.
    UFUNCTION(BlueprintCallable, Category="Aoi|Expression")
    void SetMorphPreview(float HappyEyes, float JawOpen, float TongueUp, float IrisScale);
    uint8 PreviewMask = 0;
    uint8 ActivePreviewMask = 0;
    void LogMorphWeights(const TCHAR* Label) const;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") bool bFollowCamera = true;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") bool bAutoBlink = true;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") FVector2D ExtraBlink = FVector2D::ZeroVector;
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") FName FaceSlot = TEXT("AutoFace");
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") FName HeadBone = TEXT("Head");
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Aoi") FVector EyePosition = FVector::ZeroVector;
    UFUNCTION(BlueprintCallable, Category="Aoi") bool InitializeFace(USkeletalMeshComponent* Mesh);
    UFUNCTION(BlueprintCallable, Category="Aoi") void SetExpression(EAoiExpression Expression, float Weight = 1.f, float Seconds = 0.24f);
    UFUNCTION(BlueprintCallable, Category="Aoi") void SetFacePose(FAoiPose Pose, float Seconds = 0.18f);
    UFUNCTION(BlueprintCallable, Category="Aoi") void SetViseme(EAoiViseme Viseme, float Strength = 1.f);
    UFUNCTION(BlueprintCallable, Category="Aoi") void SetSpeechWeights(float A, float I, float U, float E, float O);
    UFUNCTION(BlueprintCallable, Category="Aoi") void SetGaze(float Right, float Up);
    UFUNCTION(BlueprintCallable, Category="Aoi") void BlinkOnce();
    UFUNCTION(BlueprintCallable, Category="Aoi") void ResetFace();
    virtual void BeginPlay() override;
    virtual void TickComponent(float Dt, ELevelTick TickType, FActorComponentTickFunction* TickFunction) override;
private:
    UPROPERTY(Transient) TObjectPtr<UMaterialInstanceDynamic> Dynamic;
    UPROPERTY(Transient) TObjectPtr<USkeletalMeshComponent> TargetMesh;
    void RefreshPreset();
    void ResetMorphWeights();
    void BindMorphTargets();
    TArray<FName> ShapeNames;
    TArray<FName> ManualNames;
    TArray<FName> CorrectionNames;
    float ManualTarget[4]={}, ManualCurrent[4]={};
    AoiChannels::FExpression ShapeStart, ShapeCurrent, ShapeGoal;
    bool bUsingPreset=false;
    EAoiExpression Active=EAoiExpression::Neutral;
    float WeightScale=1.f, SmoothedIntensity=1.f, SmoothedBold=0.f;
    FTransform RefHead;
    FAoiPose Start, Current, Goal;
    float Elapsed=0, Fade=0, BlinkTime=1.f, NextBlink=2.8f;
    float Speech[5]={}, Desired[5]={};
    FVector2D Offset=FVector2D::ZeroVector, Aim=FVector2D::ZeroVector;
};
