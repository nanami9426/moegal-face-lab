#include "AoiFaceComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Engine/SkeletalMesh.h"
#include "Animation/MorphTarget.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "Camera/PlayerCameraManager.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Modules/ModuleManager.h"

IMPLEMENT_MODULE(FDefaultModuleImpl, AoiFace)

namespace {
#include "AoiPresetTable.inl"
static const TCHAR* const ShapeKeys[] = {
    TEXT("Joy"),TEXT("Angry"),TEXT("Sad"),TEXT("Surprise"),TEXT("Blink_R"),TEXT("Blink_L"),
    TEXT("Viseme_A"),TEXT("Viseme_I"),TEXT("Viseme_U"),TEXT("Viseme_E"),TEXT("Viseme_O"),
    TEXT("LookLeft"),TEXT("LookRight"),TEXT("LookUp"),TEXT("LookDown")
};
static_assert(UE_ARRAY_COUNT(ShapeKeys)==AoiChannels::Count);
static const TCHAR* const ManualKeys[] = {
    TEXT("HappyEyes"),TEXT("JawOpen"),TEXT("TongueUp"),TEXT("IrisSmall"),TEXT("IrisLarge")
};
static_assert(UE_ARRAY_COUNT(ManualKeys)==AoiChannels::ManualCount);
static const TCHAR* const CorrectionKeys[] = {
    TEXT("JoyBrow"),TEXT("JoyLid_R"),TEXT("JoyLid_L"),TEXT("JoyMouth"),
    TEXT("AngryBrow"),TEXT("AngryLid_R"),TEXT("AngryLid_L"),TEXT("AngryMouth"),
    TEXT("SadBrow"),TEXT("SadLid_R"),TEXT("SadLid_L"),TEXT("SadMouth"),
    TEXT("SurpriseBrow"),TEXT("SurpriseLid_R"),TEXT("SurpriseLid_L"),TEXT("SurpriseMouth"),
    TEXT("BlinkMid_R"),TEXT("BlinkMid_L")
};
static_assert(UE_ARRAY_COUNT(CorrectionKeys)==AoiChannels::CorrectionCount);
static_assert(int32(EAoiExpression::Joy)==1 && int32(EAoiExpression::Wink)==5);

FName FindShape(USkeletalMesh* Asset,const TCHAR* Key)
{
    // Exact names win. FBX blend-shape nodes may add a prefix or suffix.
    if(UMorphTarget* Exact=Asset->FindMorphTarget(FName(Key))) return Exact->GetFName();
    const int32 Length=FCString::Strlen(Key);
    FName Match=NAME_None;
    for(const TObjectPtr<UMorphTarget>& Morph:Asset->GetMorphTargets())
    {
        if(!Morph) continue;
        const FString Name=Morph->GetName();
        int32 At=Name.Find(Key,ESearchCase::IgnoreCase);
        if(At==INDEX_NONE) continue;
        const int32 After=At+Length;
        if((At>0 && FChar::IsAlnum(Name[At-1])) || (After<Name.Len() && FChar::IsAlnum(Name[After]))) continue;
        if(!Match.IsNone())
        {
            UE_LOG(LogTemp,Warning,TEXT("AOI_MORPH ambiguous channel %s"),Key);
            return NAME_None;
        }
        Match=Morph->GetFName();
    }
    return Match;
}
FAoiPose FromRow(const float (&Row)[11])
{
    FAoiPose P;
    P.Blink=FVector2D(Row[0],Row[1]);
    P.Brow=FVector2D(Row[2],Row[3]);
    P.Gaze=FVector2D(Row[4],Row[5]);
    P.Tilt=Row[6]; P.Happy=Row[7]; P.Jaw=Row[8]; P.Smile=Row[9]; P.Round=Row[10];
    return P;
}
float Unit(float X) {return FMath::Clamp(X,0.f,1.f);}
float Signed(float X) {return FMath::Clamp(X,-1.f,1.f);}
float SmoothTowards(float X,float Target,float Speed,float Dt)
{
    const float Next=FMath::Lerp(X,Target,1.f-FMath::Exp(-Speed*Dt));
    return FMath::Abs(Next-Target)<.0001f ? Target : Next;
}
FAoiPose MixPose(const FAoiPose& X, const FAoiPose& Y, float T)
{
    FAoiPose P;
    P.Blink=X.Blink+(Y.Blink-X.Blink)*T;
    P.Brow=X.Brow+(Y.Brow-X.Brow)*T;
    P.Gaze=X.Gaze+(Y.Gaze-X.Gaze)*T;
    P.Tilt=FMath::Lerp(X.Tilt,Y.Tilt,T);
    P.Happy=FMath::Lerp(X.Happy,Y.Happy,T);
    P.Jaw=FMath::Lerp(X.Jaw,Y.Jaw,T);
    P.Smile=FMath::Lerp(X.Smile,Y.Smile,T);
    P.Round=FMath::Lerp(X.Round,Y.Round,T);
    return P;
}
}
UAoiFaceComponent::UAoiFaceComponent()
{
    PrimaryComponentTick.bCanEverTick=true;
    PrimaryComponentTick.TickGroup=TG_PostUpdateWork;
}
void UAoiFaceComponent::BeginPlay()
{
    Super::BeginPlay();
    if(!TargetMesh && GetOwner()) InitializeFace(GetOwner()->FindComponentByClass<USkeletalMeshComponent>());
}
bool UAoiFaceComponent::InitializeFace(USkeletalMeshComponent* Mesh)
{
    if(!IsValid(Mesh) || !Mesh->GetSkeletalMeshAsset()) return false;
    const int32 Slot=Mesh->GetMaterialIndex(FaceSlot);
    if(Slot==INDEX_NONE) return false;
    ResetMorphWeights();
    TargetMesh=Mesh;
    BindMorphTargets();
    Dynamic=bMorphDriven ? nullptr : Mesh->CreateDynamicMaterialInstance(Slot);
    if(!bMorphDriven && !Dynamic) return false;
    RefHead=FTransform::Identity;
    int32 Bone=Mesh->GetBoneIndex(HeadBone);
    const FReferenceSkeleton& Sk=Mesh->GetSkeletalMeshAsset()->GetRefSkeleton();
    while(Bone!=INDEX_NONE) {
        RefHead=RefHead*Sk.GetRefBonePose()[Bone];
        Bone=Sk.GetParentIndex(Bone);
    }
    return true;
}
void UAoiFaceComponent::BindMorphTargets()
{
    USkeletalMesh* Asset=TargetMesh->GetSkeletalMeshAsset();
    ShapeNames.Reset();
    FString Found;
    int32 Bound=0;
    for(const TCHAR* Key:ShapeKeys)
    {
        FName Name=FindShape(Asset,Key);
        ShapeNames.Add(Name);
        if(!Name.IsNone())
        {
            Found+=FString::Printf(TEXT(" %s=%s"),Key,*Name.ToString());
            ++Bound;
        }
    }
    bMorphDriven=!ShapeNames[AoiChannels::BlinkR].IsNone();
    UE_LOG(LogTemp,Display,TEXT("AOI_MORPH enabled=%d matched=%d total=%d%s"),
           int(bMorphDriven),Bound,Asset->GetMorphTargets().Num(),*Found);
    if(bMorphDriven && Bound<AoiChannels::Count)
        UE_LOG(LogTemp,Warning,TEXT("AOI_MORPH incomplete binding %d/%d"),Bound,int32(AoiChannels::Count));
    ManualNames.Reset();
    CorrectionNames.Reset();
    bRegionalMix=false;
    PreviewMask=0;
    if(bMorphDriven)
    {
        int32 Extras=0;
        FString PreviewNames;
        for(int32 I=0;I<AoiChannels::ManualCount;++I)
        {
            const FName Name=FindShape(Asset,ManualKeys[I]);
            ManualNames.Add(Name);
            if(Name.IsNone()) continue;
            PreviewMask|=uint8(1<<I);
            ++Extras;
            PreviewNames+=FString::Printf(TEXT(" %s=%s"),ManualKeys[I],*Name.ToString());
        }
        UE_LOG(LogTemp,Display,TEXT("AOI_MANUAL matched=%d%s"),Extras,*PreviewNames);
        int32 Matched=0;
        FString Names;
        for(const TCHAR* Key:CorrectionKeys)
        {
            const FName Name=FindShape(Asset,Key);
            CorrectionNames.Add(Name);
            if(Name.IsNone()) continue;
            ++Matched;
            Names+=FString::Printf(TEXT(" %s=%s"),Key,*Name.ToString());
        }
        bRegionalMix=Matched==AoiChannels::CorrectionCount && Bound==AoiChannels::Count;
        UE_LOG(LogTemp,Display,TEXT("AOI_CORRECTIVES enabled=%d matched=%d%s"),int(bRegionalMix),Matched,*Names);
        if(Matched && !bRegionalMix)
            UE_LOG(LogTemp,Warning,TEXT("AOI_CORRECTIVES incomplete set, using full-face mixer"));
    }
    ResetMorphWeights();
}

void UAoiFaceComponent::ResetMorphWeights()
{
    ActivePreviewMask=0;
    for(int32 I=0;I<4;++I) ManualCurrent[I]=ManualTarget[I]=0.f;
    if(!bMorphDriven || !IsValid(TargetMesh)) return;
    for(FName Name:ShapeNames)
        if(!Name.IsNone()) TargetMesh->SetMorphTarget(Name,0.f,true);
    for(FName Name:ManualNames)
        if(!Name.IsNone()) TargetMesh->SetMorphTarget(Name,0.f,true);
    for(FName Name:CorrectionNames)
        if(!Name.IsNone()) TargetMesh->SetMorphTarget(Name,0.f,true);
}

void UAoiFaceComponent::LogMorphWeights(const TCHAR* Label) const
{
    if(!bMorphDriven || !IsValid(TargetMesh)) return;
    FString Values;
    for(int32 I=0;I<ShapeNames.Num();++I)
    {
        if(ShapeNames[I].IsNone()) continue;
        const float Weight=TargetMesh->GetMorphTarget(ShapeNames[I]);
        if(FMath::Abs(Weight)>.0001f)
            Values+=FString::Printf(TEXT(" %s=%.4f"),ShapeKeys[I],Weight);
    }
    for(int32 I=0;I<ManualNames.Num();++I)
    {
        if(ManualNames[I].IsNone()) continue;
        const float Weight=TargetMesh->GetMorphTarget(ManualNames[I]);
        if(FMath::Abs(Weight)>.0001f)
            Values+=FString::Printf(TEXT(" %s=%.4f"),ManualKeys[I],Weight);
    }
    if(bRegionalMix)
    {
        for(int32 I=0;I<CorrectionNames.Num();++I)
        {
            const float Weight=TargetMesh->GetMorphTarget(CorrectionNames[I]);
            if(FMath::Abs(Weight)>.0001f)
                Values+=FString::Printf(TEXT(" %s=%.4f"),CorrectionKeys[I],Weight);
        }
    }
    UE_LOG(LogTemp,Display,TEXT("AOI_MORPH_SHOT %s%s"),Label,Values.IsEmpty()?TEXT(" neutral"):*Values);
}

void UAoiFaceComponent::SetMorphPreview(float HappyEyes,float JawOpen,float TongueUp,float IrisScale)
{
    if(!bMorphDriven) return;
    const auto Available=[this](int32 I){return (PreviewMask & (1<<I))!=0;};
    const float Tongue=Available(AoiChannels::JawOpen) && Available(AoiChannels::TongueUp) ? Unit(TongueUp) : 0.f;
    const float Jaw=Available(AoiChannels::JawOpen) ? FMath::Max(Unit(JawOpen),Tongue) : 0.f;
    const float Happy=Available(AoiChannels::HappyEyes) ? Unit(HappyEyes) : 0.f;
    // A signed crossfade passes through neutral between mutually exclusive poses.
    ManualTarget[0]=Jaw>0.f ? -Jaw : (bRegionalMix ? 0.f : Happy);
    ManualTarget[3]=bRegionalMix ? Happy : 0.f;
    ManualTarget[1]=Tongue;
    ManualTarget[2]=Available(IrisScale<0.f ? AoiChannels::IrisSmall : AoiChannels::IrisLarge) ? Signed(IrisScale) : 0.f;
}

void UAoiFaceComponent::SetExpressionIntensity(float Intensity)
{
    ExpressionIntensity=Unit(Intensity);
}

void UAoiFaceComponent::RefreshPreset()
{
    const int32 Index=FMath::Clamp(int32(Active),0,5);
    const float Weight=WeightScale*SmoothedIntensity;
    const FAoiPose Art=MixPose(FromRow(Gentle[Index]),FromRow(Bold[Index]),SmoothedBold);
    Goal=MixPose(FAoiPose(),Art,Weight);
    ShapeGoal=AoiChannels::Preset(Index,Weight);
    // Preset morphs already include the desired expression. Only explicit
    // gaze offsets and the camera are added on top of those authored shapes.
    if(bMorphDriven) Goal.Gaze=FVector2D::ZeroVector;
}

void UAoiFaceComponent::SetExpression(EAoiExpression Expression,float Weight,float Seconds)
{
    if(!bUsingPreset || Seconds<=0.f)
    {
        SmoothedIntensity=Unit(ExpressionIntensity);
        SmoothedBold=bBoldExpressions?1.f:0.f;
    }
    bUsingPreset=true; Active=Expression; WeightScale=Unit(Weight);
    Start=Current; ShapeStart=ShapeCurrent; Elapsed=0; Fade=Seconds;
    RefreshPreset();
    if(Seconds<=0.f) { Current=Goal; ShapeCurrent=ShapeGoal; }
}

void UAoiFaceComponent::SetFacePose(FAoiPose Pose,float Seconds)
{
    bUsingPreset=false;
    Start=Current; Goal=Pose; Elapsed=0; Fade=Seconds;
    ShapeStart=ShapeCurrent; ShapeGoal={};
    ShapeGoal.Channel[AoiChannels::BlinkR]=Unit(Pose.Blink.X);
    ShapeGoal.Channel[AoiChannels::BlinkL]=Unit(Pose.Blink.Y);
    if(Seconds<=0.f) { Current=Goal; ShapeCurrent=ShapeGoal; }
}
void UAoiFaceComponent::SetViseme(EAoiViseme V,float Strength)
{
    for(int i=0;i<5;i++) Desired[i]=(int(V)==i+1)?Unit(Strength):0;
}
void UAoiFaceComponent::SetSpeechWeights(float A,float I,float U,float E,float O)
{
    float W[]={Unit(A),Unit(I),Unit(U),Unit(E),Unit(O)};
    float Total=FMath::Max(1.f,W[0]+W[1]+W[2]+W[3]+W[4]);
    for(int i=0;i<5;i++) Desired[i]=W[i]/Total;
}
void UAoiFaceComponent::SetGaze(float Right,float Up) {Offset={Signed(Right),Signed(Up)};}
void UAoiFaceComponent::BlinkOnce() {BlinkTime=0; NextBlink=FMath::FRandRange(2.7f,5.4f);}
void UAoiFaceComponent::ResetFace()
{
    SetFacePose(FAoiPose(),0); SetViseme(EAoiViseme::Rest); Offset=Aim=FVector2D::ZeroVector;
    for(float& W:Speech) W=0;
    BlinkTime=1; NextBlink=2.8f; ExtraBlink=FVector2D::ZeroVector;
    ResetMorphWeights();
}
void UAoiFaceComponent::TickComponent(float Dt,ELevelTick TickType,FActorComponentTickFunction* TickFunction)
{
    Super::TickComponent(Dt,TickType,TickFunction);
    AdvanceFace(Dt);
}
void UAoiFaceComponent::AdvanceFace(float Dt)
{
    if(!IsValid(TargetMesh) || (!bMorphDriven && !IsValid(Dynamic))) return;
    if(bUsingPreset)
    {
        SmoothedIntensity=SmoothTowards(SmoothedIntensity,Unit(ExpressionIntensity),18.f,Dt);
        SmoothedBold=SmoothTowards(SmoothedBold,bBoldExpressions?1.f:0.f,18.f,Dt);
        RefreshPreset();
    }
    Elapsed+=Dt;
    const float Alpha=Fade<=0 ? 1.f : AoiChannels::Ease(Elapsed/Fade);
    Current=MixPose(Start,Goal,Alpha);
    ShapeCurrent=AoiChannels::Interpolate(ShapeStart,ShapeGoal,Alpha);
    BlinkTime+=Dt;
    const float Closure=bMorphDriven
        ? FMath::Max(ShapeCurrent.Channel[AoiChannels::BlinkR],ShapeCurrent.Channel[AoiChannels::BlinkL])
        : float(FMath::Max(Current.Blink.X,Current.Blink.Y));
    if(bAutoBlink && (NextBlink-=Dt)<=0 && Closure<.7f) BlinkOnce();
    const float Lid=AoiChannels::Ease(BlinkTime/.083f)*(1-AoiChannels::Ease((BlinkTime-.115f)/.116f));
    FVector2D DesiredAim=Offset;
    APlayerController* PC=GetWorld()->GetFirstPlayerController();
    if(bFollowCamera && PC && PC->PlayerCameraManager) {
        FTransform Head=TargetMesh->GetSocketTransform(HeadBone);
        FVector InRest=RefHead.TransformPosition(Head.InverseTransformPosition(PC->PlayerCameraManager->GetCameraLocation()));
        FVector Dir=(InRest-EyePosition).GetSafeNormal();
        DesiredAim+=FVector2D(-Dir.Y*1.36,Dir.Z*1.7);
    }
    Aim+=(DesiredAim-Aim)*(1-FMath::Exp(-19.f*Dt));
    FVector2D Look=Current.Gaze+Aim;
    float Voice=0;
    for(int i=0;i<5;i++) { Speech[i]=FMath::Lerp(Speech[i],Desired[i],1-FMath::Exp(-32.f*Dt)); Voice+=Speech[i]; }
    if(bMorphDriven)
    {
        AoiChannels::FOutput Out=AoiChannels::Resolve(ShapeCurrent,Lid,
            ExtraBlink.X,ExtraBlink.Y,Speech,Look.X,Look.Y);
        for(int32 I=0;I<4;++I) ManualCurrent[I]=SmoothTowards(ManualCurrent[I],ManualTarget[I],30.f,Dt);
        const float Jaw=FMath::Max(0.f,-ManualCurrent[0]);
        auto Requested=AoiChannels::Preview(ManualCurrent[0],Jaw,FMath::Min(ManualCurrent[1],Jaw),ManualCurrent[2]);
        if(bRegionalMix) Requested.Channel[AoiChannels::HappyEyes]=ManualCurrent[3];
        AoiChannels::FCorrections Extra;
        const auto Manual=bRegionalMix ? AoiChannels::ComposeCorrected(Out,Requested,Extra) : AoiChannels::Compose(Out,Requested);
        if(bRegionalMix)
            for(int32 I=0;I<CorrectionNames.Num();++I)
                TargetMesh->SetMorphTarget(CorrectionNames[I],Extra.Channel[I],true);
        // Write zeros as well, so switching from a pose removes its old targets.
        for(int32 I=0;I<ShapeNames.Num();++I)
            if(!ShapeNames[I].IsNone())
                TargetMesh->SetMorphTarget(ShapeNames[I],Out.Channel[I],true);
        ActivePreviewMask=0;
        for(int32 I=0;I<ManualNames.Num();++I)
        {
            if(ManualNames[I].IsNone()) continue;
            TargetMesh->SetMorphTarget(ManualNames[I],Manual.Channel[I],true);
            if(Manual.Channel[I]>.01f) ActivePreviewMask|=uint8(1<<I);
        }
        return;
    }
    const float Rest=1-Unit(Voice);
    Dynamic->SetVectorParameterValue(TEXT("Gaze"),FLinearColor(Signed(Look.X),Signed(Look.Y),0,0));
    Dynamic->SetVectorParameterValue(TEXT("Blink"),FLinearColor(AoiChannels::Close(Current.Blink.X,Lid,ExtraBlink.X),AoiChannels::Close(Current.Blink.Y,Lid,ExtraBlink.Y),0,0));
    Dynamic->SetVectorParameterValue(TEXT("Brow"),FLinearColor(Signed(Current.Brow.X),Signed(Current.Brow.Y),0,0));
    Dynamic->SetVectorParameterValue(TEXT("AIU"),FLinearColor(Speech[0],Speech[1],Speech[2],0));
    Dynamic->SetScalarParameterValue(TEXT("Tilt"),Signed(Current.Tilt));
    Dynamic->SetScalarParameterValue(TEXT("Happy"),Unit(Current.Happy));
    Dynamic->SetScalarParameterValue(TEXT("Jaw"),Unit(Current.Jaw)*Rest);
    Dynamic->SetScalarParameterValue(TEXT("Smile"),Signed(Current.Smile));
    Dynamic->SetScalarParameterValue(TEXT("VowelE"),Speech[3]);
    Dynamic->SetScalarParameterValue(TEXT("VowelO"),Speech[4]+Unit(Current.Round)*Rest);
}


