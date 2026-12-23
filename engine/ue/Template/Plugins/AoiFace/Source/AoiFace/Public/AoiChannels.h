#pragma once

// Engine-independent expression math, also exercised by the Win64 unit test.
namespace AoiChannels
{
enum ETarget : int
{
    Joy, Angry, Sad, Surprise, BlinkR, BlinkL,
    VoiceA, VoiceI, VoiceU, VoiceE, VoiceO, LookLeft, LookRight, LookUp, LookDown, Count
};

struct FExpression
{
    // Presets already contain eyelid and mouth animation. Only independent
    // closures are sent to the two extra blink shapes.
    float Channel[6] = {};
};
struct FOutput
{
    float Channel[Count] = {};
};
enum EManual : int { HappyEyes, JawOpen, TongueUp, IrisSmall, IrisLarge, ManualCount };
struct FPreview
{
    float Channel[ManualCount] = {};
};
inline float Clamp01(float X)
{
    return (X > 0.f) ? (X < 1.f ? X : 1.f) : 0.f;
}
inline float Close(float Base, float Auto, float Extra)
{
    return 1.f-(1.f-Clamp01(Base))*(1.f-Clamp01(Auto))*(1.f-Clamp01(Extra));
}
inline float Ease(float X)
{
    X=Clamp01(X);
    return X*X*(3.f-2.f*X);
}
inline FExpression Preset(int Expression, float Weight)
{
    FExpression Result;
    const float W=Clamp01(Weight);
    if(Expression>=1 && Expression<=4)
    {
        Result.Channel[Expression-1]=W;
    }
    else if(Expression==5)
    {
        Result.Channel[Joy]=.35f*W;
        Result.Channel[BlinkR]=W;
    }
    return Result;
}
inline FExpression Interpolate(const FExpression& From, const FExpression& To, float T)
{
    FExpression Result;
    for(int I=0;I<6;++I)
    {
        Result.Channel[I]=From.Channel[I]*(1.f-T)+To.Channel[I]*T;
    }
    return Result;
}
inline FOutput Resolve(const FExpression& Active, float AutomaticBlink,
                       float ExtraR, float ExtraL, const float (&Speech)[5], float Right, float Up)
{
    FOutput Out;
    for(int I=0;I<4;++I) Out.Channel[I]=Clamp01(Active.Channel[I]);
    Out.Channel[BlinkR]=Close(Active.Channel[BlinkR],AutomaticBlink,ExtraR);
    Out.Channel[BlinkL]=Close(Active.Channel[BlinkL],AutomaticBlink,ExtraL);
    for(int I=0;I<5;++I) Out.Channel[VoiceA+I]=Clamp01(Speech[I]);
    Out.Channel[LookLeft]=Clamp01(-Right);
    Out.Channel[LookRight]=Clamp01(Right);
    Out.Channel[LookUp]=Clamp01(Up);
    Out.Channel[LookDown]=Clamp01(-Up);
    return Out;
}

// Preview-only controls are separate from the fifteen automatic channels.
// Pressing a mouth key takes priority over smiling eyelids. The signed iris
// slider passes through neutral so both radii can never be applied together.
inline FPreview Preview(float Happy, float Jaw, float Tongue, float Iris)
{
    FPreview Out;
    Out.Channel[TongueUp]=Clamp01(Tongue);
    Out.Channel[JawOpen]=Clamp01(Jaw>Tongue ? Jaw : Tongue);
    Out.Channel[HappyEyes]=Out.Channel[JawOpen]>0.f ? 0.f : Clamp01(Happy);
    Out.Channel[IrisSmall]=Clamp01(-Iris);
    Out.Channel[IrisLarge]=Clamp01(Iris);
    return Out;
}

// Called only on the mesh branch. Full-face targets contain their own lip
// and lid deltas, so moderate these while speech and both blinks take over.
inline FPreview Compose(FOutput& Out, const FPreview& Requested)
{
    FPreview Manual=Requested;
    float Voice=0.f;
    for(int I=VoiceA;I<=VoiceO;++I) Voice+=Out.Channel[I];
    const float Rest=1.f-Clamp01(Voice);
    const float R=Out.Channel[BlinkR], L=Out.Channel[BlinkL];
    const float Both=R<L ? R : L;
    const float Either=R>L ? R : L;
    // An explicit wink and normal closures always retain their own motion.
    Manual.Channel[HappyEyes]*=1.f-Either;
    Manual.Channel[JawOpen]*=Rest;
    Manual.Channel[TongueUp]*=Rest;
    const float Weight=(.20f+.80f*Rest)*(1.f-.96f*Both)*
                       (1.f-Manual.Channel[HappyEyes])*(1.f-Manual.Channel[JawOpen]);
    for(int I=Joy;I<=Surprise;++I) Out.Channel[I]*=Weight;
    return Manual;
}

// Regional blending layout. Four regions per original mood in Joy..Surprise order,
// followed by one midpoint correction per eye.
enum ERegion : int { Brow, LidR, LidL, Mouth, RegionCount };
enum : int { MidR=4*RegionCount, MidL, CorrectionCount };
struct FCorrections
{
    float Channel[CorrectionCount] = {};
};
inline FPreview ComposeCorrected(FOutput& Out, FPreview Manual, FCorrections& Extra)
{
    float V=0.f;
    for(int I=VoiceA;I<=VoiceO;++I) V+=Out.Channel[I];
    V=Clamp01(V);
    const float R=Out.Channel[BlinkR], L=Out.Channel[BlinkL];
    Manual.Channel[HappyEyes]*=1.f-(R>L ? R : L);
    Manual.Channel[JawOpen]*=1.f-V;
    Manual.Channel[TongueUp]*=1.f-V;
    const float Happy=Manual.Channel[HappyEyes];
    for(int I=Joy;I<=Surprise;++I)
    {
        const float Active=Out.Channel[I];
        const float Parts[RegionCount]={
            1.f,Clamp01(1.f-R-Happy),Clamp01(1.f-L-Happy),
            (1.f-V*(I==Joy ? .60f : .88f))*(1.f-Manual.Channel[JawOpen])
        };
        // Reuse the original full-face target for the common amount. The
        // residuals are nonnegative, including during a mood transition.
        float Base=1.f;
        for(float Part:Parts) if(Part<Base) Base=Part;
        Out.Channel[I]=Active*Base;
        for(int K=0;K<RegionCount;++K)
            Extra.Channel[I*RegionCount+K]=Active*(Parts[K]-Base);
    }
    Extra.Channel[MidR]=4.f*R*(1.f-R);
    Extra.Channel[MidL]=4.f*L*(1.f-L);
    return Manual;
}
}

