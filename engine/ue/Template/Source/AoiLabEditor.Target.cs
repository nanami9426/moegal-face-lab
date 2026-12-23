using UnrealBuildTool;
public class AoiLabEditorTarget : TargetRules
{
    public AoiLabEditorTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Editor;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
        ExtraModuleNames.Add("AoiLab");
    }
}
