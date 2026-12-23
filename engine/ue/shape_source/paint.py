"""Static RGB inputs shared by the Custom and VRM4U Lit graphs."""
import unreal as u
lib=u.EditorAssetLibrary
edit=u.MaterialEditingLibrary
TEX_PATH='/Game/Aoi/Materials/'

def setp(obj,**pairs):
    for name,value in pairs.items():obj.set_editor_property(name,value)
    return obj

def mesh_usage(material):
    edit.set_base_material_usage(material,u.MaterialUsage.MATUSAGE_SKELETAL_MESH)
    edit.set_base_material_usage(material,u.MaterialUsage.MATUSAGE_MORPH_TARGETS)

def link(a,b,key='',output=''):
    if not edit.connect_material_expressions(a,output,b,key):
        raise RuntimeError('Missing input '+key+' from '+str(a)+' to '+str(b))

def inject(m,face,as_function=False):
    create=edit.create_material_expression_in_function if as_function else edit.create_material_expression
    def expr(kind,x,y,**kw):
        return setp(create(m,getattr(u,'MaterialExpression'+kind),x,y),**kw)
    texture=lib.load_asset(TEX_PATH+('T_Skin' if face else 'T_Body'))
    assert texture and texture.get_editor_property('srgb')
    uv=expr('TextureCoordinate',-1340,-650,coordinate_index=1 if face else 0)
    sample=expr('TextureSample',-1030,-650,texture=texture,sampler_type=u.MaterialSamplerType.SAMPLERTYPE_COLOR)
    link(uv,sample,'UVs')
    # The standard RGB pin already contains UE's linearized sRGB sample.
    return sample,expr

def cel(m,face):
    color,expr=inject(m,face)
    normal=expr('PixelNormalWS',-1530,220)
    z=expr('ComponentMask',-1300,220,r=False,g=False,b=True,a=False)
    link(normal,z)
    weight=expr('SmoothStep',-1040,220,const_min=-.70,const_max=-.15)
    link(z,weight,'Value')
    shadow=expr('Constant3Vector',-1040,-240,constant=u.LinearColor(.875,.846,.861,1.))
    bright=expr('Constant3Vector',-1040,-10,constant=u.LinearColor(1.,1.,1.,1.))
    tone=expr('LinearInterpolate',-700,0)
    link(shadow,tone,'A')
    link(bright,tone,'B')
    link(weight,tone,'Alpha')
    product=expr('Multiply',-350,-440)
    link(color,product,'A')
    link(tone,product,'B')
    return product

