#include "../../Plugins/AoiFace/Source/AoiFace/Public/AoiChannels.h"
#include "../../Source/AoiLab/AoiMixTimeline.h"
#include <cassert>
#include <cmath>
#include <cstdio>

using namespace AoiChannels;
static bool nearf(float a,float b) { return std::abs(a-b)<.00001f; }
int main()
{
    static_assert(Count==15 && ManualCount==5);
    int checks=0;
    float silence[5]={};
    for(int mood=1;mood<=4;++mood)
    for(int vowel=0;vowel<5;++vowel)
    for(int v=0;v<=10;++v)
    for(int r=0;r<=10;++r)
    for(int l=0;l<=10;++l)
    {
        const float right=r/10.f,left=l/10.f,voice=v/10.f;
        float speech[5]={};
        speech[vowel]=voice;
        FOutput out=Resolve(Preset(mood,1.f),0,right,left,speech,.2f,-.3f);
        const FPreview extra=Compose(out,{});
        const float both=right<left ? right : left;
        const float scale=(1.f-.8f*voice)*(1.f-.96f*both);
        assert(nearf(out.Channel[mood-1],scale));
        assert(nearf(out.Channel[VoiceA+vowel],voice));
        assert(nearf(out.Channel[BlinkR],right) && nearf(out.Channel[BlinkL],left));
        assert(nearf(out.Channel[LookRight],.2f) && nearf(out.Channel[LookDown],.3f));
        for(float w:extra.Channel) assert(w==0);
        auto corrected=Resolve(Preset(mood,1.f),0,right,left,speech,0,0);
        FCorrections residual;
        ComposeCorrected(corrected,{},residual);
        const int index=(mood-1)*RegionCount;
        const float base=corrected.Channel[mood-1];
        assert(nearf(base+residual.Channel[index+Brow],1.f));
        assert(nearf(base+residual.Channel[index+LidR],1.f-right));
        assert(nearf(base+residual.Channel[index+LidL],1.f-left));
        assert(nearf(base+residual.Channel[index+Mouth],1.f-(mood==1?.60f:.88f)*voice));
        assert(nearf(residual.Channel[MidR],4.f*right*(1.f-right)));
        assert(nearf(residual.Channel[MidL],4.f*left*(1.f-left)));
        for(float w:residual.Channel) assert(w>=0 && w<=1.000001f);
        ++checks;
    }
    auto wink=Resolve(Preset(5,1.f),0,0,0,silence,0,0);
    auto extras=Compose(wink,Preview(1,0,0,0));
    assert(wink.Channel[BlinkR]==1 && wink.Channel[BlinkL]==0);
    assert(wink.Channel[Joy]==.35f && extras.Channel[HappyEyes]==0);
    auto smile=Resolve(Preset(1,1),0,0,0,silence,0,0);
    extras=Compose(smile,Preview(1,0,0,1));
    assert(extras.Channel[HappyEyes]==1 && smile.Channel[Joy]==0);
    assert(extras.Channel[IrisLarge]==1 && extras.Channel[IrisSmall]==0);
    auto jaw=Resolve(Preset(2,1),0,0,0,silence,0,0);
    extras=Compose(jaw,Preview(1,1,0,-1));
    assert(extras.Channel[HappyEyes]==0 && extras.Channel[JawOpen]==1 && extras.Channel[TongueUp]==0);
    assert(jaw.Channel[Angry]==0 && extras.Channel[IrisLarge]==0 && extras.Channel[IrisSmall]==1);
    auto tongue=Resolve(Preset(0,1),0,0,0,silence,0,0);
    extras=Compose(tongue,Preview(0,0,1,0));
    assert(extras.Channel[JawOpen]==1 && extras.Channel[TongueUp]==1);
    float voice[5]={.25f,.25f,.25f,.25f,0};
    auto blend=Resolve(Preset(3,1),1,0,0,voice,0,0);
    extras=Compose(blend,Preview(0,1,1,0));
    assert(extras.Channel[JawOpen]==0 && extras.Channel[TongueUp]==0);
    assert(nearf(blend.Channel[Sad],.008f));
    auto clear=Resolve(Preset(0,1),0,0,0,silence,0,0);
    extras=Compose(clear,Preview(0,0,0,0));
    for(float f:clear.Channel) assert(f==0);
    for(float f:extras.Channel) assert(f==0);
    static_assert(CorrectionCount==18);
    FCorrections correction;
    auto both=Preview(0,1,1,0);
    both.Channel[HappyEyes]=1;
    auto joy=Resolve(Preset(1,1),0,.5f,.25f,silence,0,0);
    auto manual=ComposeCorrected(joy,both,correction);
    assert(manual.Channel[HappyEyes]==.5f && manual.Channel[JawOpen]==1 && manual.Channel[TongueUp]==1);
    assert(correction.Channel[LidR]==0 && correction.Channel[LidL]==.25f);
    assert(correction.Channel[Brow]==1 && correction.Channel[Mouth]==0);
    ComposeCorrected(clear,{},correction);
    for(float f:correction.Channel) assert(f==0);
    for(int f=0;f<AoiMix::Frames;++f)
    {
        const auto sample=AoiMix::Sample(f);
        assert(sample.Right>=0.f && sample.Right<=1.f && sample.Left>=0.f && sample.Left<=1.f);
        assert(sample.Yaw==((f>=120 && f<180)?48.f:0.f));
        if(f>=60 && f<120)
        {
            const auto side=AoiMix::Sample(f+60);
            assert(sample.Mood==side.Mood && sample.Voice==side.Voice && sample.Right==side.Right);
        }
    }
    assert(AoiMix::Sample(29).Tongue==1 && AoiMix::Sample(29).Jaw==1);
    assert(AoiMix::Sample(90).Right==1 && AoiMix::Sample(90).Voice==3);
    assert(AoiMix::Sample(192).Right==.5f && AoiMix::Sample(192).Left==.5f);
    assert(AoiMix::Sample(200).Right==1 && AoiMix::Sample(200).Left==1);
    assert(AoiMix::Sample(224).Right==1 && AoiMix::Sample(224).Left==0);
    std::printf("PASS: %d speech/blink combinations per mixer, 15 + 5 + 18 channels, %d timeline frames.\n",checks,AoiMix::Frames);
}
