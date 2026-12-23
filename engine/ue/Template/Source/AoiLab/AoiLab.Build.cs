using UnrealBuildTool;
public class AoiLab : ModuleRules
{
    public AoiLab(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage=PCHUsageMode.UseExplicitOrSharedPCHs;
        PublicDependencyModuleNames.AddRange(new string[]{"Core","CoreUObject","Engine","InputCore","AoiFace"});
    }
}
