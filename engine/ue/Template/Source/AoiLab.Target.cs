using UnrealBuildTool;
public class AoiLabTarget : TargetRules
{
    public AoiLabTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Game;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
        ExtraModuleNames.Add("AoiLab");
    }
}
