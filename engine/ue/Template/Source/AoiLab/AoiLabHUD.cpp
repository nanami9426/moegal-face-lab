#include "AoiLabHUD.h"

#include "Engine/Canvas.h"
#include "Engine/Engine.h"
#include "Engine/Font.h"

void AAoiLabHUD::DrawHUD()
{
    Super::DrawHUD();
    if (!bPanel || !Canvas || !GEngine || Canvas->SizeX <= 0 || Canvas->SizeY <= 0)
    {
        return;
    }

    UFont* Typeface = GEngine->GetLargeFont();
    if (!Typeface)
    {
        Typeface = GEngine->GetMediumFont();
    }
    if (!Typeface)
    {
        return;
    }

    // Keep the middle of the portrait clear. Layout units are relative to
    // a 1600 x 900 viewport, independently anchored to its left and right.
    const float S = FMath::Min(Canvas->SizeX / 1600.0f, Canvas->SizeY / 900.0f);
    const float W = Canvas->SizeX / S;
    const float H = Canvas->SizeY / S;
    const float PX = W - 282.0f;
    const float PY = (H - 828.0f) * 0.5f;
    const FLinearColor Paper = FLinearColor::FromSRGBColor(FColor(255, 250, 244, 250));
    const FLinearColor Cream = FLinearColor::FromSRGBColor(FColor(255, 248, 239));
    const FLinearColor Ink = FLinearColor::FromSRGBColor(FColor(78, 42, 46));
    const FLinearColor Wine = FLinearColor::FromSRGBColor(FColor(112, 47, 59));
    const FLinearColor Rose = FLinearColor::FromSRGBColor(FColor(178, 65, 82));
    const FLinearColor Dust = FLinearColor::FromSRGBColor(FColor(137, 92, 88));
    const FLinearColor Petal = FLinearColor::FromSRGBColor(FColor(255, 221, 213));
    const FLinearColor Wash = FLinearColor::FromSRGBColor(FColor(249, 233, 226));
    const FLinearColor Rule = FLinearColor::FromSRGBColor(FColor(229, 203, 193));
    const FLinearColor Shade(0.13f, 0.038f, 0.048f, 0.10f);

    auto Rect = [&](float X, float Y, float DX, float DY, FLinearColor Tint)
    {
        if (DX > 0.0f && DY > 0.0f)
        {
            DrawRect(Tint, X * S, Y * S, FMath::Max(1.0f, DX * S), FMath::Max(1.0f, DY * S));
        }
    };
    // Measure using the active engine font, including when the font falls back.
    // The final parameter aligns left (0), centre (0.5), or right (1).
    auto Print = [&](const FString& Str, float X, float CY, float MaxW, float MaxH,
                     FLinearColor Tint, float Align = 0.0f)
    {
        if (Str.IsEmpty())
        {
            return;
        }
        float TW = 0.0f, TH = 0.0f;
        GetTextSize(Str, TW, TH, Typeface, 1.0f);
        const float Fit = S * FMath::Min(MaxW / FMath::Max(1.0f, TW), MaxH / FMath::Max(1.0f, TH));
        const float TX = X * S + (MaxW * S - TW * Fit) * Align;
        const float TY = CY * S - 0.5f * TH * Fit;
        DrawText(Str, Tint, FMath::RoundToFloat(TX), FMath::RoundToFloat(TY), Typeface, Fit);
    };
    auto Spark = [&](float X, float Y, float R, FLinearColor Tint)
    {
        Rect(X - 0.10f * R, Y - R, 0.20f * R, 2.0f * R, Tint);
        Rect(X - 0.70f * R, Y - 0.10f * R, 1.40f * R, 0.20f * R, Tint);
        Rect(X - 0.21f * R, Y - 0.44f * R, 0.42f * R, 0.88f * R, Tint);
        Rect(X - 0.37f * R, Y - 0.25f * R, 0.74f * R, 0.50f * R, Tint);
    };
    auto Cap = [&](const FString& KeyName, float X, float CY, float DX, bool Active)
    {
        Rect(X, CY - 13, DX, 28, Active ? Wine : Rule);
        Rect(X, CY - 13, DX, 26, Active ? Rose : Wash);
        Print(KeyName, X + 2, CY, DX - 4, 19, Active ? Cream : Wine, 0.5f);
    };
    auto Section = [&](const TCHAR* Heading, float CY)
    {
        Rect(PX + 20, PY + CY - 6, 3, 12, Rose);
        Print(Heading, PX + 31, PY + CY, 127, 18, Rose);
    };

    // Masthead and compact live readout.
    Rect(40, 40, 224, 68, Shade);
    Rect(36, 36, 224, 68, Paper);
    Rect(36, 36, 54, 68, Wine);
    Spark(61, 71, 16, Petal);
    Spark(74, 55, 5, Cream);
    Print(TEXT("AOI"), 102, 70, 65, 38, Wine);
    Rect(36,119,246,234,Paper);
    Rect(36,119,246,40,Wine);
    Print(bToon?TEXT("VRM4U   /   MToon Lit"):TEXT("Custom   /   Unlit"),52,139,214,22,Cream);
    Cap(TEXT("M"),52,181,31,bToon);
    Print(TEXT("Switch material"),96,181,169,21,Ink);
    Cap(TEXT("C"),52,217,31,false);
    Print(TEXT("Hold eyes closed"),96,217,169,21,Ink);
    Cap(TEXT("J K"),52,253,45,false);
    Print(FString::Printf(TEXT("Light  %d deg"),FMath::RoundToInt(LightAngle)),110,253,145,21,Ink);
    if(bShapes)
    {
        Print(TEXT("Morph targets"),52,289,205,21,Ink);
        if(PreviewMask)
        {
            const TCHAR* Keys[]={TEXT("7"),TEXT("8"),TEXT("9"),TEXT("Z"),TEXT("X")};
            const TCHAR* Channels[]={TEXT("Happy eyes"),TEXT("Open jaw"),TEXT("Tongue up"),TEXT("Smaller iris"),TEXT("Larger iris")};
            int32 Rows=0;
            for(int32 I=0;I<5;++I) if(PreviewMask & (1<<I)) ++Rows;
            Rect(40,373,246,50+Rows*36,Shade);
            Rect(36,369,246,50+Rows*36,Paper);
            Rect(36,369,246,38,Wine);
            Print(TEXT("Hold to preview"),52,388,210,21,Cream);
            float Y=429.f;
            for(int32 I=0;I<5;++I)
            {
                if(!(PreviewMask & (1<<I))) continue;
                const bool Active=(ActivePreviewMask & (1<<I))!=0;
                Cap(Keys[I],52,Y,31,Active);
                Print(Channels[I],96,Y,169,21,Active ? Rose : Ink);
                Y+=36.f;
            }
        }
    }
    else
    {
        Cap(TEXT("G"),52,289,31,bBold);
        Print(bBold?TEXT("Bold expressions"):TEXT("Soft expressions"),96,289,169,21,Ink);
    }
    Cap(TEXT("Up / Dn"),52,325,65,false);
    Print(FString::Printf(TEXT("Mood  %d%%"),FMath::RoundToInt(Intensity*100.f)),129,325,134,21,Ink);
    Rect(177, 58, 1, 24, Rule);
    Print(TEXT("FACE LAB"), 188, 71, 62, 17, Rose);

    const float SY = H - 108.0f;
    Rect(40, SY + 4, 348, 72, Shade);
    Rect(36, SY, 348, 72, Paper);
    Rect(36, SY, 4, 72, Rose);
    Rect(181, SY + 15, 1, 42, Rule);
    Rect(270, SY + 15, 1, 42, Rule);
    Print(TEXT("EXPRESSION"), 55, SY + 21, 112, 16, Dust);
    Print(Label, 55, SY + 47, 113, 25, Wine);
    Print(TEXT("VOWEL"), 198, SY + 21, 59, 16, Dust);
    Print(Vowel, 198, SY + 47, 59, 25, Rose);
    Print(TEXT("ORBIT"), 287, SY + 21, 78, 16, Dust);
    Print(FString::Printf(TEXT("%+d deg"), FMath::RoundToInt(Angle)), 287, SY + 47, 83, 22, Ink);
    if (bDemo)
    {
        Rect(36, SY + 69, 348, 3, Rule);
        Rect(36, SY + 69, 348 * FMath::Clamp(Progress, 0.0f, 1.0f), 3, Rose);
    }

    // Help rail, 246 layout units wide. The keys do not cover the face.
    Rect(PX + 4, PY + 4, 246, 828, Shade);
    Rect(PX, PY, 246, 828, Paper);
    Rect(PX, PY, 246, 62, Wine);
    Print(TEXT("Controls"), PX + 20, PY + 31, 155, 32, Cream);
    Spark(PX + 211, PY + 32, 12, Petal);
    Spark(PX + 223, PY + 19, 5, Cream);

    Section(TEXT("EXPRESSIONS"), 91);
    static const TCHAR* const Poses[] = {
        TEXT("Neutral"), TEXT("Joy"), TEXT("Angry"), TEXT("Sad"), TEXT("Surprise"), TEXT("Wink")
    };
    for (int32 I = 0; I < 6; ++I)
    {
        const float CY = PY + 129 + 40 * I;
        const bool Active = Label.Equals(Poses[I], ESearchCase::IgnoreCase);
        if (Active)
        {
            Rect(PX + 11, CY - 18, 224, 36, Petal);
            Spark(PX + 216, CY, 7, Rose);
        }
        Cap(FString::FromInt(I + 1), PX + 20, CY, 31, Active);
        Print(Poses[I], PX + 65, CY, 135, 22, Active ? Wine : Ink);
    }
    Rect(PX + 20, PY + 360, 206, 1, Rule);
    Section(TEXT("VOWELS"), 388);
    Print(TEXT("HOLD"), PX + 169, PY + 388, 57, 16, Dust, 1.0f);
    static const TCHAR* const Sounds[] = {TEXT("A"), TEXT("I"), TEXT("U"), TEXT("E"), TEXT("O")};
    for (int32 I = 0; I < 5; ++I)
    {
        Cap(Sounds[I], PX + 20 + 43 * I, PY + 427, 34, Vowel.Equals(Sounds[I], ESearchCase::IgnoreCase));
    }

    Rect(PX + 20, PY + 462, 206, 1, Rule);
    Section(TEXT("PLAYBACK"), 490);
    auto ToggleRow = [&](float CY, const TCHAR* KeyName, const TCHAR* Caption, bool Enabled)
    {
        Cap(KeyName, PX + 20, PY + CY, 55, false);
        Print(Caption, PX + 86, PY + CY, 95, 21, Ink);
        Print(Enabled ? TEXT("ON") : TEXT("OFF"), PX + 187, PY + CY, 39, 17, Enabled ? Rose : Dust, 1.0f);
    };
    ToggleRow(527, TEXT("Space"), TEXT("Demo"), bDemo);
    ToggleRow(565, TEXT("F"), TEXT("Eye follow"), bFollow);
    ToggleRow(603, TEXT("B"), TEXT("Auto blink"), bBlinks);
    Cap(TEXT("H"), PX + 20, PY + 641, 55, false);
    Print(TEXT("Hide panel"), PX + 86, PY + 641, 140, 21, Ink);

    Rect(PX + 20, PY + 673, 206, 1, Rule);
    Section(TEXT("CAMERA"), 701);
    auto ViewRow = [&](float CY, const TCHAR* KeyName, const TCHAR* Caption)
    {
        Cap(KeyName, PX + 20, PY + CY, 55, false);
        Print(Caption, PX + 86, PY + CY, 140, 21, Ink);
    };
    ViewRow(736, TEXT("LMB"), TEXT("Drag to orbit"));
    ViewRow(771, TEXT("Wheel"), TEXT("Zoom"));
    ViewRow(806, TEXT("R"), TEXT("Reset view"));
}
