"""Modela o banco de dados em código e grava assets/modelos/banco.glb
Uso: python ferramentas/banco.py (a loja precisa existir: as cores saem dela)"""
import io, math
from pathlib import Path
import cv2, numpy as np, trimesh
from PIL import Image
from nucleo import linear as lin
MOD=Path(__file__).resolve().parent.parent/'assets/modelos'
pi=math.pi
hx=lambda h:np.array([int(h[i:i+2],16) for i in(0,2,4)],float)
def pick(glb,node,f):
    a=np.array(trimesh.load(MOD/glb).geometry[node].visual.material.baseColorTexture.convert('RGB').resize((512,512))).reshape(-1,3); h=cv2.cvtColor(a[None],cv2.COLOR_RGB2HSV)[0]; return np.median(a[f(h)],0)
teal=pick('loja.glb','loja',lambda h:(h[:,0]>75)&(h[:,0]<95)&(h[:,1]>60)&(h[:,2]>140)); cr=pick('loja.glb','loja',lambda h:(h[:,0]>10)&(h[:,0]<30)&(h[:,1]<50)&(h[:,1]>15)&(h[:,2]>215)); org=pick('loja.glb','loja',lambda h:(h[:,0]<15)&(h[:,1]>150)&(h[:,2]>215))
W=3072; Hs=520; S=W/(2*pi*.322); T=np.zeros((Hs*3+700,W,3),np.float32); TH=T.shape[0]
LT,LC=teal*.5,hx('7D6853')
X=lambda a:W/2+a/(2*pi)*W            # angle 0 = front
def poly(img,pts,c): cv2.fillPoly(img,[np.round(np.array(pts)*16).astype(np.int32)],tuple(map(float,c)),cv2.LINE_AA,4)
def ln(img,pts,c,w): cv2.polylines(img,[np.round(np.array(pts)*16).astype(np.int32)],False,tuple(map(float,c)),w,cv2.LINE_AA,4)
def prof(h): return np.array([(.25,0),(.272,0),(.312,.038),(.322,.052),(.322,h-.045),(.316,h-.022),(.303,h-.006),(.287,h)])
def strip(k,h):
    q=prof(h); s=np.r_[0,np.cumsum(np.hypot(*np.diff(q,axis=0).T))]; L=s[-1]; im=np.zeros((Hs,W,3),np.uint8); im[:]=cr
    y=lambda v:Hs*(1-np.interp(v,q[:,1],s)/L) ; d=math.radians
    yb,yl,yt=y(.045),y(h*.5),y(h-.03)
    for c in(0,pi,-pi):
        a=d(35); poly(im,[(X(c-a)+18,Hs),(X(c-a),yb),(X(c-a),yt),(X(c-a)+20,0),(X(c+a)-20,0),(X(c+a),yt),(X(c+a),yb),(X(c+a)-18,Hs)],teal)
    if k<2:
        for c in(pi/2,-pi/2):
            a=d(30); yy=y(h*.66) if k else y(h*.6); poly(im,[(X(c-a),Hs),(X(c-a),yy+26),(X(c-a)+26,yy),(X(c+a)-26,yy),(X(c+a),yy+26),(X(c+a),Hs)],teal); ln(im,[(X(c-a),Hs),(X(c-a),yy+26),(X(c-a)+26,yy),(X(c+a)-26,yy),(X(c+a),yy+26),(X(c+a),Hs)],LT,6)
    tm=(np.abs(im.astype(float)-teal).sum(2)<60)
    ov=im.copy()
    for v in(yb,yl,yt): cv2.line(ov,(0,int(v)),(W,int(v)),(1,2,3),4)
    mk=(ov!=im).any(2)
    im=im.astype(np.float32); al=.75; im[mk]=im[mk]*(1-al)+np.where(tm[mk][:,None],LT,LC)*al
    im=im.clip(0,255).astype(np.uint8).copy()
    for c in(0,pi,-pi):
        a=d(35)
        for z in(-1,1): ln(im,[(X(c+z*a)-z*18,Hs),(X(c+z*a),yb),(X(c+z*a),yt),(X(c+z*a)-z*20,0)],LT,7)
    if k==2:
        for c in(0,pi,-pi):
            for z in(-1,1):
                for v in(h*.22,h*.78): p=(int(X(c+z*d(41))),int(y(v))); cv2.circle(im,p,12,tuple(map(float,cr*.8)),-1,cv2.LINE_AA); cv2.circle(im,p,12,tuple(map(float,LC)),4,cv2.LINE_AA)
    g=np.interp(np.arange(Hs),[0,yt,yb,Hs],[1.04,1.02,.97,.82])[:,None,None]
    return (im*g).clip(0,255),q,s/L
meshes={}                 # node -> list of (v,n,f,uv)
def addm(g,v,n,f,uv): meshes.setdefault(g,[]).append((np.asarray(v,float),np.asarray(n,float),np.asarray(f,int),np.asarray(uv,float)))
def lathe(g,q,uvf,N=72,flat=.55):
    q=np.asarray(q,float); d=np.diff(q,axis=0); sn=np.c_[d[:,1],-d[:,0]]; sn/=np.linalg.norm(sn,axis=1)[:,None]
    for i in range(len(d)):
        ns=[]
        for j,o in((i,i-1),(i+1,i+1)):
            nn=sn[i].copy()
            if 0<=o<len(d) and sn[i]@sn[o]>flat: nn=sn[i]+sn[o]; nn/=np.linalg.norm(nn)
            ns.append(nn)
        a=np.linspace(-pi,pi,N+1); v=[];n=[];uv=[]
        for e in(0,1):
            r,y=q[i+e]; v.append(np.c_[r*np.sin(a),np.full(N+1,y),r*np.cos(a)]); n.append(np.c_[ns[e][0]*np.sin(a),np.full(N+1,ns[e][1]),ns[e][0]*np.cos(a)]); uv.append(uvf(i+e,a))
        k=np.arange(N); f=np.r_[np.c_[k,k+1,k+N+2],np.c_[k,k+N+2,k+N+1]]; addm(g,np.vstack(v),np.vstack(n),f,np.vstack(uv))
cells={}
def cell(name,c):
    i=len(cells); x=1500+i%8*180; y=Hs*3+40+i//8*180; T[y:y+160,x:x+160]=c; cells[name]=((x+80)/W,1-(y+80)/TH)
cell('neck',hx('6B5F58'));cell('org',org);cell('orgd',org*.82);cell('cream',cr);cell('dark',hx('17202B'));cell('luz',hx('FFF3D6'))
flat=lambda c:(lambda i,a:np.tile(cells[c],(len(a),1)))
# base: own strip painted orange with a line
yb0=Hs*3+420; T[yb0:yb0+260]=org; T[yb0+150:yb0+260]*=.9; cv2.line(T,(0,yb0+95),(W,yb0+95),tuple(map(float,org*.6)),5,cv2.LINE_AA)
bq=[(.30,0),(.35,0),(.356,.012),(.352,.03),(.335,.088),(.325,.1),(.305,.106),(.2,.106)]
vb=[250,235,225,200,100,70,40,10]
lathe('banco',bq,lambda i,a:np.c_[(X(a)/W).clip(.001,.999),np.full(len(a),1-(yb0+vb[i])/TH)])
h=.262; gap=.036; y=.106
top=np.zeros((700,700,3),np.uint8); top[:]=cr; cv2.circle(top,(350,350),312,tuple(map(float,teal)),-1,cv2.LINE_AA); cv2.circle(top,(350,350),312,tuple(map(float,LT)),7,cv2.LINE_AA); cv2.circle(top,(350,350),250,tuple(map(float,teal*.8)),4,cv2.LINE_AA)
T[Hs*3:Hs*3+400,0:400]=cv2.resize(top,(400,400),interpolation=cv2.INTER_AREA)
ds=[]
for k in range(3):
    lathe('banco',[(.268,y-.004),(.268,y+gap+.004)],flat('neck')); y+=gap
    im,q,vv=strip(k,h); T[Hs*k:Hs*(k+1)]=im; ds.append(y)
    lathe('banco',q+[0,y],lambda i,a,k=k,vv=vv:np.c_[(X(a)/W).clip(.0005,.9995),np.full(len(a),1-(Hs*k+np.clip(Hs*(1-vv[i]),2,Hs-3))/TH)])
    a=np.linspace(-pi,pi,73); v=np.r_[np.c_[.287*np.sin(a),np.full(73,y+h),.287*np.cos(a)],[[0,y+h,0]]]
    uv=np.c_[(200+v[:,0]/.287*196)/W,1-(Hs*3+200+v[:,2]/.287*196)/TH]; i=np.arange(72); addm('banco',v,np.tile([0,1,0],(74,1)),np.c_[i,i+1,np.full(72,73)],uv); y+=h
R=.322
def wrap(x,yy,o): a=x/R; return np.array([(R+o)*math.sin(a),yy,(R+o)*math.cos(a)])
def rr(w,hh,r,n=8):
    p=[]
    for cx,cy,a0 in((w-r,hh-r,0),(-w+r,hh-r,90),(-w+r,-hh+r,180),(w-r,-hh+r,270)):
        for i in range(n+1): t=math.radians(a0+90*i/n); p.append((cx+r*math.cos(t),cy+r*math.sin(t)))
    out=[]
    for i in range(len(p)):
        a,b=np.array(p[i]),np.array(p[(i+1)%len(p)]); m=max(1,int(np.hypot(*(b-a))/.025)); out+= [a+(b-a)*j/m for j in range(m)]
    o=[out[0]]
    for q in out[1:]:
        if np.hypot(*(q-o[-1]))>.004: o.append(q)
    if np.hypot(*(o[0]-o[-1]))<.004: o.pop()
    return np.array(o)
def frame(g,w,hh,r,cy,t=.0125,M=8):
    p=rr(w,hh,r); K=len(p); v=[];n=[]
    for i in range(K):
        d=p[(i+1)%K]-p[i-1]; d/=np.hypot(*d); o=np.array([d[1],-d[0]])
        for j in range(M):
            c,s=math.cos(2*pi*j/M),math.sin(2*pi*j/M); C=wrap(p[i][0],cy+p[i][1],.008); Q=wrap(p[i][0]+o[0]*t*c,cy+p[i][1]+o[1]*t*c,.008+t*1.15*s); v.append(Q); n.append((Q-C)/np.linalg.norm(Q-C))
    f=[]
    for i in range(K):
        for j in range(M): a,b,c,d=i*M+j,i*M+(j+1)%M,((i+1)%K)*M+(j+1)%M,((i+1)%K)*M+j; f+=[(a,b,c),(a,c,d)]
    v=np.array(v);n=np.array(n);f=np.array(f); tr=v[f]; 
    if (np.cross(tr[:,1]-tr[:,0],tr[:,2]-tr[:,0])*n[f].mean(1)).sum()<0: f=f[:,::-1]
    addm(g,v,n,f,np.tile(cells['org'],(len(v),1)))
def panel(g,w,hh,cy,o=.007,N=20,r=None):
    v=[];n=[];uv=[]
    for i in range(N+1):
        x=-w+2*w*i/N; e=hh
        if r and w-abs(x)<r: e=hh-r+math.sqrt(max(0,r*r-(r-(w-abs(x)))**2))
        for s in(-1,1): v.append(wrap(x,cy+s*e,o)); n.append([math.sin(x/R),0,math.cos(x/R)]); uv.append((i/N,.5+s*e/hh/2))
    f=[t for i in range(N) for t in((2*i,2*i+2,2*i+3),(2*i,2*i+3,2*i+1))]; addm(g,v,n,f,uv if g=='tela' else np.tile(cells['dark'],(len(v),1)))
cy=ds[2]+h*.5; frame('banco',.118,.074,.022,cy); panel('tela',.112,.068,cy)
cy=ds[1]+h*.5; frame('banco',.215,.05,.05,cy); panel('fenda',.213,.048,cy,r=.048,N=40)
for k,an in enumerate((-40,0,40)):
    A=math.radians(an); cy=ds[0]+h*.5; frame('banco',.056,.056,.0559,cy); m=meshes['banco'].pop()
    ro=np.array([[math.cos(A),0,math.sin(A)],[0,1,0],[-math.sin(A),0,math.cos(A)]]); addm('banco',m[0]@ro.T,m[1]@ro.T,m[2],m[3])
    v=[];n=[]
    for i in range(7):
        for j in range(25): p=i/6*pi/2*.98; t=2*pi*j/24; d=np.array([math.sin(p)*math.cos(t),math.sin(p)*math.sin(t),math.cos(p)]); v.append([d[0]*.053,cy+d[1]*.053,R+.004+d[2]*.024]); e=d*[1,1,2.2]; n.append(e/np.linalg.norm(e))
    f=[t for i in range(6) for j in range(24) for t in((i*25+j,(i+1)*25+j,(i+1)*25+j+1),(i*25+j,(i+1)*25+j+1,i*25+j+1))]
    addm(f'luz{k+1}',np.array(v)@ro.T,np.array(n)@ro.T,f,np.tile(cells['luz'],(len(v),1)))
PM=trimesh.visual.material.PBRMaterial; b=io.BytesIO(); Image.fromarray(T.clip(0,255).astype(np.uint8)).save(b,'JPEG',quality=92); b.seek(0)
mt=PM(name='pintura',baseColorTexture=Image.open(b),metallicFactor=0.,roughnessFactor=.75); ml=PM(name='contorno',baseColorFactor=lin('33291F'),metallicFactor=0.,roughnessFactor=1.); s=trimesh.Scene(); tot=0
for g,L in meshes.items():
    o=0;F=[]
    for m in L: F.append(m[2]+o); o+=len(m[0])
    v,n,uv=(np.vstack([m[i] for m in L]) for i in(0,1,3)); F=np.vstack(F); tot+=len(F)
    mat=PM(name=g,baseColorFactor=lin('17202B'),metallicFactor=0.,roughnessFactor=.75) if g=='tela' else mt
    s.add_geometry(trimesh.Trimesh(v,F,vertex_normals=n,visual=trimesh.visual.TextureVisuals(uv=uv,material=mat),process=False),node_name=g,geom_name=g)
    if g=='banco':
        w=trimesh.Trimesh(v,F,process=False); w.merge_vertices(merge_tex=True,merge_norm=True,digits_vertex=5); n=w.vertex_normals; v=w.vertices+n*.0035; tot+=len(w.faces)
        s.add_geometry(trimesh.Trimesh(v,w.faces[:,::-1],vertex_normals=-n,visual=trimesh.visual.TextureVisuals(uv=np.zeros((len(v),2)),material=ml),process=False),node_name='contorno_banco',geom_name='contorno_banco')
s.export(str(MOD/'banco.glb'),include_normals=True); print('banco.glb:',tot,'triângulos com o contorno')
