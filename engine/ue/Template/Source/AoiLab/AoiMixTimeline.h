#pragma once
#include "AoiChannels.h"

namespace AoiMix
{
constexpr int Frames=240;
constexpr float Step=1.f/30.f;
struct FSample
{
    int Mood=0, Voice=0;
    float Yaw=0, Jaw=0, Tongue=0, Right=0, Left=0;
};
inline float Pulse(int Frame,int Begin,int Peak,int Hold,int End)
{
    return AoiChannels::Ease(float(Frame-Begin)/(Peak-Begin))*
           AoiChannels::Ease(float(End-Frame)/(End-Hold));
}
inline FSample Sample(int Frame)
{
    FSample Out;
    if(Frame<60)
    {
        Out.Jaw=Pulse(Frame,4,16,42,52);
        Out.Tongue=Pulse(Frame,19,27,33,41);
    }
    else
    {
        Out.Mood=1;
        if(Frame<180)
        {
            const int T=Frame%60;
            Out.Yaw=Frame>=120 ? 48.f : 0.f;
            // The same speech timing and closure from front and oblique views.
            if(T>=8 && T<58) Out.Voice=1+(T-8)/10;
            Out.Left=Out.Right=Pulse(T,26,30,31,35);
        }
        else
        {
            // Slow symmetric blink, then a right-only blink. Half-closure
            // frames are exact because Ease(0.5) is exactly 0.5.
            Out.Left=Pulse(Frame,186,198,202,214);
            Out.Right=Out.Left+Pulse(Frame,218,224,226,232);
        }
    }
    return Out;
}
}
