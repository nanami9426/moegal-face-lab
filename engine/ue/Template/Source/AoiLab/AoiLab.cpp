#include "AoiLab.h"
#include "Misc/ConfigCacheIni.h"
#include "AoiLabHUD.h"
#include "AoiFaceComponent.h"
#include "AoiMixTimeline.h"
#include "Camera/CameraComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Engine/SkeletalMesh.h"
#include "Engine/StaticMesh.h"
#include "GameFramework/PlayerController.h"
#include "Materials/MaterialInterface.h"
#include "Materials/MaterialParameterCollection.h"
#include "Kismet/KismetMaterialLibrary.h"
#include "Misc/App.h"
#include "Misc/CommandLine.h"
#include "Misc/Paths.h"
#include "UnrealClient.h"
#include "UObject/ConstructorHelpers.h"
#if WITH_EDITOR
#include "ShaderCompiler.h"
#endif

IMPLEMENT_PRIMARY_GAME_MODULE(FDefaultGameModuleImpl,AoiLab,"AoiLab");
AAoiLabGameMode::AAoiLabGameMode()
{
    DefaultPawnClass=AAoiLabPawn::StaticClass();
    HUDClass=AAoiLabHUD::StaticClass();
}
AAoiLabPawn::AAoiLabPawn()
{
    PrimaryActorTick.bCanEverTick=true;
    RootComponent=CreateDefaultSubobject<USceneComponent>(TEXT("Scene"));
    Model=CreateDefaultSubobject<USkeletalMeshComponent>(TEXT("Aoi"));
    Model->SetupAttachment(RootComponent);
    static ConstructorHelpers::FObjectFinder<USkeletalMesh> Hero(TEXT("/Game/Aoi/Model/SK_Aoi.SK_Aoi"));
    if(Hero.Succeeded()) Model->SetSkeletalMesh(Hero.Object);
    Model->SetCollisionEnabled(ECollisionEnabled::NoCollision);
    Face=CreateDefaultSubobject<UAoiFaceComponent>(TEXT("Expressions"));
    Lens=CreateDefaultSubobject<UCameraComponent>(TEXT("Portrait"));
    Lens->SetupAttachment(RootComponent);
    Lens->SetFieldOfView(21);
    Lens->bConstrainAspectRatio=false;
    Stage=CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Studio"));
    Stage->SetupAttachment(RootComponent);
    Stage->SetCollisionEnabled(ECollisionEnabled::NoCollision);
    Stage->SetCastShadow(false);
    static ConstructorHelpers::FObjectFinder<UStaticMesh> Box(TEXT("/Engine/BasicShapes/Cube.Cube"));
    static ConstructorHelpers::FObjectFinder<UMaterialInterface> BG(TEXT("/Game/Aoi/Materials/M_Studio.M_Studio"));
    if(Box.Succeeded()) Stage->SetStaticMesh(Box.Object);
    if(BG.Succeeded()) Stage->SetMaterial(0,BG.Object);
    Stage->SetRelativeScale3D(FVector(60));
    KeyLight=CreateDefaultSubobject<UDirectionalLightComponent>(TEXT("Key"));
    KeyLight->SetupAttachment(RootComponent);
    KeyLight->SetMobility(EComponentMobility::Movable);
    KeyLight->SetAtmosphereSunLight(true);
    KeyLight->SetAtmosphereSunLightIndex(0);
    KeyLight->SetCastShadows(false);
    KeyLight->SetIntensity(6.f);
    static ConstructorHelpers::FObjectFinder<UMaterialParameterCollection> MPC(TEXT("/VRM4U/MaterialUtil/MToonUtil/MPC_MToon.MPC_MToon"));
    ToonLighting=MPC.Object;
    static ConstructorHelpers::FObjectFinder<UMaterialInterface> TB(TEXT("/Game/Aoi/Toon/MI_MToonBody.MI_MToonBody"));
    static ConstructorHelpers::FObjectFinder<UMaterialInterface> TF(TEXT("/Game/Aoi/Toon/MI_MToonFace.MI_MToonFace"));
    ToonBody=TB.Object;
    ToonFace=TF.Object;
}
void AAoiLabPawn::SetMToonGain(float Value)
{
    CurrentGain=FMath::Clamp(Value,.1f,3.f);
    if (ToonLighting)
        UKismetMaterialLibrary::SetVectorParameterValue(this,ToonLighting,TEXT("LightColorScaleAll"),FLinearColor(CurrentGain,CurrentGain,CurrentGain,0));
    UE_LOG(LogTemp,Display,TEXT("AOI_GAIN %.3f"),CurrentGain);
}
void AAoiLabPawn::SetStudioLight(float Azimuth)
{
    LightAngle=FRotator::ClampAxis(Azimuth);
    KeyLight->SetRelativeRotation(FRotator(-28,180.-LightAngle,0));
    if(bCheck)UE_LOG(LogTemp,Display,TEXT("AOI_LIGHT %.1f %s"),LightAngle,*(-KeyLight->GetForwardVector()).ToString());
}
void AAoiLabPawn::UseMToon(bool Enabled)
{
    if(Enabled && (!ToonBody || !ToonFace)){UE_LOG(LogTemp,Error,TEXT("AOI_MISSING_TOON"));return;}
    bToon=Enabled;
    int32 BodySlot=Model->GetMaterialIndex(TEXT("AutoBody"));
    int32 FaceSlot=Model->GetMaterialIndex(TEXT("AutoFace"));
    Model->SetMaterial(BodySlot,Enabled?ToonBody.Get():nullptr);
    Model->SetMaterial(FaceSlot,Enabled?ToonFace.Get():nullptr);
    if(!Face->InitializeFace(Model))UE_LOG(LogTemp,Error,TEXT("AOI_BIND_FAILED"));
    UE_LOG(LogTemp,Display,TEXT("AOI_STYLE %s face %s body %s"),bToon?TEXT("MToon"):TEXT("Custom"),*Model->GetMaterial(FaceSlot)->GetMaterial()->GetName(),*Model->GetMaterial(BodySlot)->GetMaterial()->GetName());
}
void AAoiLabPawn::BeginPlay()
{
    Super::BeginPlay();
    const TCHAR* Section=TEXT("FaceLab");
    const bool bFitted=GConfig && GConfig->GetVector(Section,TEXT("EyePosition"),Face->EyePosition,GGameIni)
        && GConfig->GetVector(Section,TEXT("Focus"),Focus,GGameIni)
        && GConfig->GetFloat(Section,TEXT("HeightCm"),HeightCm,GGameIni)
        && GConfig->GetFloat(Section,TEXT("FaceScale"),FaceScale,GGameIni);
    if(!bFitted)UE_LOG(LogTemp,Error,TEXT("AOI_NO_FRAME"));
    UE_LOG(LogTemp,Display,TEXT("AOI_FRAME eyes %s focus %s height %.2f scale %.3f"),*Face->EyePosition.ToString(),*Focus.ToString(),HeightCm,FaceScale);
    bCheck=FParse::Param(FCommandLine::Get(),TEXT("AoiQA"));
    bClip=FParse::Param(FCommandLine::Get(),TEXT("AoiClip"));
    bPose=FParse::Param(FCommandLine::Get(),TEXT("AoiPose"));
    bMixClip=FParse::Param(FCommandLine::Get(),TEXT("AoiMixClip"));
    if(bMixClip)
    {
        bPose=bCheck=bClip=false;
        Face->SetComponentTickEnabled(false);
    }
    float ExpressionScale=Face->ExpressionIntensity;
    if(FParse::Value(FCommandLine::Get(),TEXT("AoiIntensity="),ExpressionScale) && FMath::IsFinite(ExpressionScale))
        Face->SetExpressionIntensity(ExpressionScale);
    if(FParse::Param(FCommandLine::Get(),TEXT("AoiBold"))) Face->bBoldExpressions=true;
    UE_LOG(LogTemp,Display,TEXT("AOI_EXPRESSION intensity=%.3f bold=%d"),Face->ExpressionIntensity,int(Face->bBoldExpressions));
    float Gain=0.925f;
    FParse::Value(FCommandLine::Get(),TEXT("AoiGain="),Gain);
    SetMToonGain(Gain);
    float Lux=6.f;
    FParse::Value(FCommandLine::Get(),TEXT("AoiLux="),Lux);
    KeyLight->SetIntensity(Lux);
    int32 Style=0;
    float Degrees=0;
    FParse::Value(FCommandLine::Get(),TEXT("AoiToon="),Style);
    FParse::Value(FCommandLine::Get(),TEXT("AoiLight="),Degrees);
    UseMToon(bMixClip || Style!=0);
    SetStudioLight(bMixClip ? 0.f : Degrees);
    if(bClip||bCheck||bPose||bMixClip){
        bShow=false; Face->bAutoBlink=false; Face->bFollowCamera=false;
        const TCHAR* Folder=bMixClip ? TEXT("MixClip") : (bClip ? TEXT("Clip") : TEXT("Proof"));
        IFileManager::Get().MakeDirectory(*(FPaths::ProjectSavedDir()/Folder),true);
        FApp::SetFixedDeltaTime(1./30.);
        FApp::SetUseFixedTimeStep(true);
    }
    UE_LOG(LogTemp,Display,TEXT("AOI_RUNTIME bones %d face %d Head %s"),Model->GetNumBones(),Model->GetMaterialIndex(TEXT("AutoFace")),*Model->GetSocketLocation(TEXT("Head")).ToString());
    Change(0,0);
    if(bMixClip)
    {
        Span=32; Yaw=Pitch=0;
        Face->ResetFace();
        Face->SetExpression(EAoiExpression::Neutral,1.f,0.f);
        UE_LOG(LogTemp,Display,TEXT("AOI_MIX_CLIP fps=30 frames=%d regions=%d"),AoiMix::Frames,int(Face->bRegionalMix));
    }
    if(bPose) {
        const TCHAR* Cmd=FCommandLine::Get();
        FParse::Value(Cmd,TEXT("AoiId="),PoseId);
        FGuid Id;
        if(PoseId.Len()!=32 || !FGuid::ParseExact(PoseId,EGuidFormats::Digits,Id)) {
            UE_LOG(LogTemp,Error,TEXT("Invalid AoiId")); FPlatformMisc::RequestExit(false);return;
        }
        PoseId=Id.ToString(EGuidFormats::Digits).ToLower();
        IFileManager::Get().MakeDirectory(*(FPaths::ProjectSavedDir()/TEXT("Poses")),true);
        auto Opt=[Cmd](const TCHAR* Name,float Default,float Lo,float Hi) {
            float Val=Default;
            FParse::Value(Cmd,Name,Val);
            return FMath::IsFinite(Val)?FMath::Clamp(Val,Lo,Hi):Default;
        };
        Yaw=Opt(TEXT("AoiYaw="),0,-90,90);Pitch=Opt(TEXT("AoiPitch="),0,-45,45);
        Span=Opt(TEXT("AoiSpan="),34,14,160);
        UE_LOG(LogTemp,Display,TEXT("AOI_POSE_CAMERA yaw=%.4f pitch=%.4f span=%.4f"),Yaw,Pitch,Span);
        Face->bFollowCamera=Opt(TEXT("AoiFollow="),1,0,1)>.5f;
        Face->SetExpression(EAoiExpression(int(Opt(TEXT("AoiMood="),0,0,5))),Opt(TEXT("AoiWeight="),1,0,1),0);
        Face->SetViseme(EAoiViseme(int(Opt(TEXT("AoiVoice="),0,0,5))),Opt(TEXT("AoiStrength="),1,0,1));
        Face->ExtraBlink=FVector2D(Opt(TEXT("AoiBlinkR="),0,0,1),Opt(TEXT("AoiBlinkL="),0,0,1));
        if(Face->bMorphDriven)
            Face->SetMorphPreview(Opt(TEXT("AoiHappyEyes="),0,0,1),Opt(TEXT("AoiJawOpen="),0,0,1),
                                  Opt(TEXT("AoiTongueUp="),0,0,1),Opt(TEXT("AoiIrisScale="),0,-1,1));
    }
    Orbit();
}
void AAoiLabPawn::Change(int32 Index,int32 Sound)
{
    if(Index!=Mood){Mood=Index;Face->SetExpression(EAoiExpression(Mood));}
    if(Sound!=Voice){Voice=Sound;Face->SetViseme(EAoiViseme(Voice));}
}
void AAoiLabPawn::Orbit()
{
    int32 W=1600,H=900;
    if(APlayerController* PC=Cast<APlayerController>(GetController())) PC->GetViewportSize(W,H);
    float Ratio=(W>0 && H>0)?float(W)/H:1.6f;
    float Blend=FMath::Clamp((Span-37.f)/96.f,0.f,1.f);
    FVector Aim=FMath::Lerp(Focus,FVector(0.,0.,HeightCm*.5),Blend);
    float Framing=Span*FMath::Lerp(FaceScale,1.13f*HeightCm/133.f,Blend);
    FVector Out=FRotator(Pitch,-Yaw,0).Vector();
    FRotator Facing=(-Out).Rotation();
    float Dist=(.5f*Framing*Ratio)/FMath::Tan(FMath::DegreesToRadians(Lens->FieldOfView*.5f));
    if(bShow) Aim+=Facing.RotateVector(FVector(0,Ratio*Framing*.052f,0));
    Lens->SetRelativeLocationAndRotation(Aim+Dist*Out,Facing);
}
void AAoiLabPawn::Demo(float T)
{
    int Id=int(T/2.f)%6;
    int Sound=0;
    static const int32 VoiceSteps[]={0,1,2,3,4,5,0,1,4,0};
    if(T>=8&&T<12) Sound=VoiceSteps[FMath::Min(9,int((T-8)*2.5f))];
    const int Poses[]={0,5,2,3,0,1};
    int Pose=Poses[Id];
    if(T>=7.18 && T<8.02) Pose=4;
    if(T>=11.55f) Pose=0;
    Change(Pose,Sound);
    Yaw=30*FMath::Sin(T*PI/6)*FMath::Cos(T*PI/6);
    Yaw+=18*FMath::Sin(T*PI/3)*FMath::Square(FMath::Sin(T*PI/6));
    Pitch=-6*FMath::Sin(T*PI/3);
    Span=33+2*FMath::Cos(T*PI/6);
}
void AAoiLabPawn::Test(float Dt)
{
    if(FScreenshotRequest::IsScreenshotRequested()) return;
    if(bMixClip)
    {
        // Advance one 1/30 s sample. Give the skeleton and camera a render
        // tick to publish it, without letting capture latency alter the mix.
        if(!bMixReady)
        {
            if(++Shot>=AoiMix::Frames){FPlatformMisc::RequestExit(false);return;}
            const auto S=AoiMix::Sample(Shot);
            Yaw=S.Yaw;
            Change(S.Mood,S.Voice);
            Face->SetMorphPreview(0.f,S.Jaw,S.Tongue,0.f);
            Face->ExtraBlink=FVector2D(S.Right,S.Left);
            Face->AdvanceFace(AoiMix::Step);
            UE_LOG(LogTemp,Display,TEXT("AOI_MIX_FRAME %04d yaw=%.1f mood=%d voice=%d jaw=%.4f tongue=%.4f right=%.4f left=%.4f"),
                Shot,S.Yaw,S.Mood,S.Voice,S.Jaw,S.Tongue,S.Right,S.Left);
            bMixReady=true;
            return;
        }
        Face->LogMorphWeights(*FString::Printf(TEXT("Mix%04d"),Shot));
        FScreenshotRequest::RequestScreenshot(FPaths::ProjectSavedDir()/FString::Printf(TEXT("MixClip/%04d.png"),Shot),false,false);
        bMixReady=false;
        return;
    }
    if(bPose) {
        if(Shot>=0){FPlatformMisc::RequestExit(false);return;}
        Shot=0;
        Face->LogMorphWeights(*PoseId);
        FScreenshotRequest::RequestScreenshot(FPaths::ProjectSavedDir()/TEXT("Poses")/(PoseId+TEXT(".png")),false,false);
        return;
    }
    if(bClip){
        if(++Shot>=360){FPlatformMisc::RequestExit(false);return;}
        Face->bFollowCamera=true;
        if(Shot==29||Shot==162||Shot==288)Face->BlinkOnce();
        Demo(Shot/30.f);
        if(Shot%30==0) Face->LogMorphWeights(*FString::Printf(TEXT("Clip%04d"),Shot));
        SetStudioLight(87.f*FMath::Square(FMath::Sin(Shot*PI/180.f)));
        FScreenshotRequest::RequestScreenshot(FPaths::ProjectSavedDir()/FString::Printf(TEXT("Clip/%04d.png"),Shot),false,false);
        return;
    }
    static const TCHAR* const Names[]={TEXT("Neutral"),TEXT("Joy"),TEXT("Angry"),TEXT("Sad"),TEXT("Surprise"),TEXT("Wink"),
        TEXT("A"),TEXT("I"),TEXT("U"),TEXT("E"),TEXT("O"),TEXT("Half"),TEXT("Blink"),TEXT("Left"),TEXT("Right"),TEXT("FollowOff"),TEXT("FollowOn"),TEXT("Low"),TEXT("Profile"),TEXT("Full"),TEXT("Mix"),TEXT("Panel"),TEXT("BlinkLow"),TEXT("BlinkSide"),TEXT("Rake"),TEXT("RakeBlink")};
    if(Clock==0){
        if(++Shot>=int32(UE_ARRAY_COUNT(Names))) {
            if(bToon){FPlatformMisc::RequestExit(false);return;}
            Shot=0;UseMToon(true);
        }
        bShow=false;Face->bAutoBlink=false;
        SetStudioLight(Shot>=24?87.f:0.f);
        Yaw=Pitch=0; Span=32; Face->ResetFace(); Face->bFollowCamera=false;
        Mood=Voice=-1;
        Change(Shot<6?Shot:0,Shot>=6&&Shot<=10?Shot-5:0);
        if(Shot==11||Shot==12){FAoiPose P; P.Blink=FVector2D(1,1)*(Shot==11?.5:1.);Face->SetFacePose(P,0);}
        if(Shot==13||Shot==14)Face->SetGaze(Shot==13?-1:1,0);
        if(Shot==15||Shot==16){Yaw=39;Face->bFollowCamera=Shot==16;}
        if(Shot==17){Pitch=-35;Yaw=-25;Span=37;Face->bFollowCamera=true;}
        if(Shot==18){Yaw=-86;Span=37;}
        if(Shot==19){Span=133;}
        if(Shot==20){Change(5,1);Yaw=-25;Face->bFollowCamera=true;}
        if(Shot==21){bShow=true;Face->bFollowCamera=true;Face->bAutoBlink=true;Span=34;}
        if(Shot==22){Pitch=-35;Yaw=-25;Span=37;}
        if(Shot==23){Yaw=39;}
        if(Shot==22||Shot==23||Shot==25)Face->ExtraBlink=FVector2D(1,1);
    }
    if((Clock+=Dt)>.45f){
        Face->LogMorphWeights(Names[Shot]);
        FScreenshotRequest::RequestScreenshot(FPaths::ProjectSavedDir()/TEXT("Proof")/(FString(bToon?TEXT("MToon_"):TEXT("Custom_"))+Names[Shot]+TEXT(".png")),false,false);
        UE_LOG(LogTemp,Display,TEXT("AOI_FRAME %s"),Names[Shot]);
        Clock=0;
    }
}

void AAoiLabPawn::Tick(float Dt)
{
    Super::Tick(Dt);
    APlayerController* PC=Cast<APlayerController>(GetController());
    if(!PC) return;
    if(!bInitializedView) {
        PC->ConsoleCommand(TEXT("ShowFlag.Tonemapper 0"),true);
        if(bMixClip) PC->ConsoleCommand(TEXT("r.AntiAliasingMethod 1"),true);
        bInitializedView=true;
    }
    AAoiLabHUD* Hud=Cast<AAoiLabHUD>(PC->GetHUD());
    if(bCheck||bClip||bPose||bMixClip){
#if WITH_EDITOR
        if(GShaderCompilingManager && GShaderCompilingManager->IsCompiling()) return;
#endif
        if(++Warmup<35) return;
        Test(Dt);
    } else {
        const FKey MKeys[]={EKeys::One,EKeys::Two,EKeys::Three,EKeys::Four,EKeys::Five,EKeys::Six};
        const FKey VKeys[]={EKeys::A,EKeys::I,EKeys::U,EKeys::E,EKeys::O};
        auto Press=[PC](const FKey& K){return PC->WasInputKeyJustPressed(K);};
        if(Press(EKeys::M)) UseMToon(!bToon);
        if(Press(EKeys::G) && !Face->bMorphDriven) Face->bBoldExpressions=!Face->bBoldExpressions;
        if(Press(EKeys::Up)) Face->SetExpressionIntensity(Face->ExpressionIntensity+.10f);
        if(Press(EKeys::Down)) Face->SetExpressionIntensity(Face->ExpressionIntensity-.10f);
        if(Press(EKeys::T)) SetMToonGain(CurrentGain==1.f?0.925f:1.f);
        if(Press(EKeys::L)) SetStudioLight(LightAngle==0?87:0);
        if(PC->IsInputKeyDown(EKeys::J)) SetStudioLight(LightAngle-65*Dt);
        if(PC->IsInputKeyDown(EKeys::K)) SetStudioLight(LightAngle+65*Dt);
        Face->ExtraBlink=PC->IsInputKeyDown(EKeys::C)?FVector2D(1,1):FVector2D(0,0);
        if(Press(EKeys::F))Face->bFollowCamera=!Face->bFollowCamera;
        if(Press(EKeys::B))Face->bAutoBlink=!Face->bAutoBlink;
        if(Press(EKeys::H))bShow=!bShow;
        if(Press(EKeys::SpaceBar)){bPlaying=!bPlaying;TimeInDemo=0;}
        if(Press(EKeys::R)){bPlaying=false;Yaw=Pitch=0;Span=34;}
        for(int32 K=0;K<6;K++) if(Press(MKeys[K])) {bPlaying=false;Change(K,0);}
        int32 KeyVoice=0;
        for(int32 K=0;K<5;K++) if(PC->IsInputKeyDown(VKeys[K])) {bPlaying=false;KeyVoice=K+1;}
        if(Face->bMorphDriven)
        {
            auto Held=[PC](const FKey& Key){return PC->IsInputKeyDown(Key) ? 1.f : 0.f;};
            const float Happy=Held(EKeys::Seven), Jaw=Held(EKeys::Eight), Tongue=Held(EKeys::Nine);
            const float Iris=Held(EKeys::X)-Held(EKeys::Z);
            if(Happy!=0.f || Jaw!=0.f || Tongue!=0.f || Iris!=0.f) bPlaying=false;
            Face->SetMorphPreview(Happy,Jaw,Tongue,Iris);
        }
        if(PC->IsInputKeyDown(EKeys::LeftMouseButton)){
            float X=0,Y=0;PC->GetInputMouseDelta(X,Y);
            bPlaying=false; Yaw=FMath::UnwindDegrees(Yaw-X*.28f);
            Pitch=FMath::Clamp(Pitch+Y*.22f,-65.f,65.f);
        }
        if(Press(EKeys::MouseScrollUp)){Span=FMath::Max(14.f,Span*.88f);bPlaying=false;}
        if(Press(EKeys::MouseScrollDown)){Span=FMath::Min(160.f,Span/.88f);bPlaying=false;}
        if(bPlaying) {TimeInDemo=FMath::Fmod(TimeInDemo+Dt,12.f);Demo(TimeInDemo);}
        else Change(Mood,KeyVoice);
    }
    Orbit();
    if(Hud){
        Hud->bToon=bToon;Hud->LightAngle=LightAngle;
        Hud->bShapes=Face->bMorphDriven;
        Hud->PreviewMask=Face->PreviewMask;
        Hud->ActivePreviewMask=Face->ActivePreviewMask;
        Hud->bBold=Face->bBoldExpressions;
        Hud->Intensity=Face->ExpressionIntensity;
        Hud->bPanel=bShow; Hud->bBlinks=Face->bAutoBlink; Hud->bFollow=Face->bFollowCamera;
        Hud->bDemo=bPlaying; Hud->Progress=TimeInDemo/12; Hud->Angle=Yaw;
        Hud->Label=StaticEnum<EAoiExpression>()->GetNameStringByValue(Mood);
        Hud->Vowel=Voice>0?StaticEnum<EAoiViseme>()->GetNameStringByValue(Voice):TEXT("-");
    }
}
