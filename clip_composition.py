"""Choose the subject of each shot, without sending frames outside the computer."""
from collections import Counter
from typing import NamedTuple
import logging
import math

import numpy as np
from PIL import Image

import visual
from portrait import WIDTH, HEIGHT, cv2
from reframe import decoder

SAMPLES_PER_SECOND = 5


class View(NamedTuple):
    cut: bool
    mode: str
    faces: list
    focus: float = .5
    content: tuple[float,float] | None = None


_PROMPTS = (
    ("一位正对镜头说话的真人主持人，室内录制的半身特写",),
    ("有坐标轴与柱条的统计图表，或有排版文字的幻灯片、表格和数字信息图",
     "带有纵横坐标轴的金融柱状图或走势图占据画面，角落可能有主持人小窗"),
    ("电子游戏的动作实况，街道、车辆、角色或远处风景的广角画面",),
    ("普通电影或摄像机广角镜头，展示室外建筑、物件或街景",),
)
_labels = None


def detect(net,frame):
    h,w = frame.shape[:2]
    dw = 416
    dh = max(32,round(h*dw/w/32)*32)
    net.setInputSize((dw,dh))
    _,boxes = net.detect(cv2.resize(frame,(dw,dh),interpolation=cv2.INTER_AREA))
    if boxes is None:
        return []
    return sorted([(float((x+bw/2)/dw),float((y+bh/2)/dh),float(bh/dh),float(bw*bh))
                   for x,y,bw,bh,*_ in boxes if bh/dh>=.08 and y/dh<.86],key=lambda f:-f[3])


def semantic_scores(frames):
    global _labels
    if not (visual.WEIGHTS/"model_quantized.onnx").is_file():
        return None
    try:
        model = visual.encoder()
        if _labels is None:
            _labels = [np.vstack([model.encode(text=p)[0] for p in group]) for group in _PROMPTS]
        images = [Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)) for frame in frames]
        vectors=model.encode(images=images)
        return np.column_stack([np.max(vectors @ group.T,axis=1) for group in _labels])
    except Exception as exc:
        logging.getLogger(__name__).warning("Local shot analysis unavailable: %s",type(exc).__name__)
        return None


def talking_layout(detections):
    present = [faces[0] for faces in detections if faces]
    if len(present) < math.ceil(len(detections)*.56):
        return "general"
    typical = np.median(np.asarray(present),axis=0)
    if typical[2] < .205:
        return "general"
    # Coexistence in the SAME frame distinguishes two people from a shot/reverse-shot.
    pairs = [faces for faces in detections if len(faces)>=2 and faces[1][3]>=faces[0][3]*.47
             and abs(faces[1][0]-faces[0][0])>.28 and faces[1][2]>.16]
    if len(pairs) >= max(7,math.ceil(len(detections)*.70)):
        x = [sorted((f[0][0],f[1][0])) for f in pairs]
        if np.max(np.std(x,axis=0))<.12:
            return "split"
    return "track"


def pick_layout(faces,scores):
    base = talking_layout(faces)
    if scores is None:
        return base
    presenter,chart,game,other = scores
    if chart >= max(presenter,game,other)+.008:
        presenters = [f[0] for f in faces if f and (f[0][0]<.31 or f[0][0]>.69)]
        return "screen" if len(presenters)>=max(2,math.ceil(len(faces)*.52)) else "chart"
    if game >= max(presenter,chart,other)+.012 or other >= max(presenter,chart,game)+.026:
        return "action"
    return base


def sample_sequence(frames):
    if len(frames)<5:
        return [frames[len(frames)//2]]
    # Graphics may animate between a chart, labels and a cutaway inside one shot.
    return [frames[round((len(frames)-1)*fraction)] for fraction in (.14,.50,.86)]


def graphic_frame(image, *, wide=False):
    """Detect flat, detailed graphics when the optional image model is unavailable."""
    if image is None:
        return False
    channels = image.astype(np.int32) >> 5
    colors = channels[:, :, 0] + 8*channels[:, :, 1] + 64*channels[:, :, 2]
    dominant = np.bincount(colors.ravel(), minlength=512).max() / colors.size
    if dominant < .36:
        return False
    edges = cv2.Canny(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 50, 140)
    if wide:
        third = image.shape[1] // 3
        return all(np.count_nonzero(side) / side.size >= .025
                   for side in (edges[:, :third], edges[:, -third:]))
    return np.count_nonzero(edges) / edges.size >= .017


def vote_scene(faces, scores, images=()):
    if scores is None:
        base = pick_layout(faces, None)
        if base in ("general", "track"):
            graphics = sum(graphic_frame(image, wide=base == "track") for image in images)
            if graphics >= max(1, math.ceil(len(images)*.6)):
                return "chart"
        return base
    choices=[pick_layout(faces,s) for s in scores]
    counts=Counter(choices)
    choice=counts.most_common(1)[0][0]
    # When visual evidence is mixed, keep wide content if a clear chart was found.
    inserts=counts["screen"]+counts["chart"]
    if inserts and (inserts>=2 or (choice=="general" and max(
        row[1]-max(row[0],row[2],row[3]) for row in scores)>.018)):
        return "screen" if counts["screen"] else "chart"
    return choice


def motion_center(activity):
    if not activity:
        return .5
    # Whole-frame pans produce similar activity across most columns. Subtract that baseline.
    weights = np.mean(activity,axis=0)
    weights = np.maximum(0,weights-np.percentile(weights,35))
    weights[:2]*=.6
    weights[-2:]*=.6
    if np.sum(weights)<14 or np.max(weights)<2.7:
        return .5
    return float(np.clip(np.average(np.linspace(0,1,len(weights)),weights=weights),.30,.70))


def separate_content(images,detections):
    """Only stack a presenter if the source has an observable side-by-side boundary."""
    faces=[row[0] for row in detections if row]
    if len(faces)<math.ceil(len(detections)*.65):
        return None
    x,_,height,_=np.median(faces,axis=0)
    if .31<x<.69 or np.std([f[0] for f in faces])>.065:
        return None
    # Locate a vertical seam through almost the entire picture. A small corner webcam
    # does not have such a seam and stays in its original, single wide composition.
    presenter_left=x<.5
    protected=max(.075,float(height)*.44)
    seams=[]
    for image in images:
        grey=cv2.cvtColor(cv2.resize(image,(224,126)),cv2.COLOR_BGR2GRAY).astype(np.int16)
        edge=np.abs(grey[9:-9,2:]-grey[9:-9,:-2])
        support=(edge>28).mean(axis=0)
        low,high=(x+protected,.42) if presenter_left else (.58,x-protected)
        a,b=int(224*low),int(224*high)
        if b<=a or np.max(support[a:b])<.76:
            return None
        seams.append((a+int(np.argmax(support[a:b]))+1)/224)
    if max(seams)-min(seams)>.045:
        return None
    seam=float(np.median(seams))
    low,high=(seam,1.) if presenter_left else (0.,seam)
    if any(low<f[0]<high for row in detections for f in row):
        return None
    return low,high


def analyze(path,begin,length,w,h,net,override="auto",report=lambda _:None):
    sw = 352 if w>=h else max(2,round(w*352/h/2)*2)
    sh = max(2,round(h*352/w/2)*2) if w>=h else 352
    scenes=[]; faces=[]; thumbnails=[]; activity=[]; prev=None
    with decoder(path,begin,length,sw,sh,fps=SAMPLES_PER_SECOND) as stream:
        while raw:=stream.read(sw*sh*3):
            if len(raw)!=sw*sh*3:
                raise ValueError("画面分析时视频帧不完整。")
            frame=np.frombuffer(raw,"uint8").reshape(sh,sw,3)
            thumb=cv2.resize(frame,(72,42),interpolation=cv2.INTER_AREA)
            delta=cv2.absdiff(thumb,prev) if prev is not None else None
            if delta is not None and delta.mean()>27 and faces:
                scenes.append((faces,sample_sequence(thumbnails),motion_center(activity)))
                faces=[];thumbnails=[];activity=[]
            elif delta is not None:
                motion=np.clip(delta[5:34].astype(np.float32)-9,0,28)
                activity.append(motion.mean(axis=(0,2)).reshape(12,6).mean(axis=1))
            if len(faces)%5==0 and override in ("auto","screen"):
                thumbnails.append(cv2.resize(frame,(224,126),interpolation=cv2.INTER_AREA))
            elif not thumbnails:
                thumbnails.append(None)
            faces.append(detect(net,frame))
            prev=thumb
    if faces:
        scenes.append((faces,sample_sequence(thumbnails),motion_center(activity)))
    results = []
    for i in range(0,len(scenes),4):
        group=scenes[i:i+4]
        pictures=[image for _,images,_ in group for image in images]
        scores=semantic_scores(pictures) if override=="auto" else None
        at=0
        for detects,images,centre in group:
            choice=override if override!="auto" else vote_scene(
                detects, scores[at:at+len(images)] if scores is not None else None, images)
            content=separate_content(images,detects) if choice=="screen" else None
            if choice=="screen" and content is None:
                choice="chart"
            if choice=="split" and talking_layout(detects)!="split":
                choice=talking_layout(detects)
            results.extend(View(n==0,choice,seen,centre,content) for n,seen in enumerate(detects))
            at+=len(images)
        if override=="auto" and len(scenes)>4:
            report(f"判断人物、图表与动作区域 · {min(i+4,len(scenes))}/{len(scenes)} 个镜头")
    return results or [View(True,"general",[])]


def crop(frame,x,y,height,out_w,out_h):
    h,w=frame.shape[:2]
    # Both axes use the same scale, including when the available image was shortened
    # to exclude burned-in subtitles or a speaker occupies a narrow panel.
    scale=min(max(2.,height)/out_h,w/out_w,h/out_h)
    width,crop_height=out_w*scale,out_h*scale
    left=min(w-width,max(0.,x-width/2))
    top=min(h-crop_height,max(0.,y-crop_height/2))
    affine=np.array([[scale,0,left+(scale-1)/2],[0,scale,top+(scale-1)/2]],dtype=np.float64)
    return cv2.warpAffine(frame,affine,(out_w,out_h),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)


def fit(frame,max_height):
    h,w=frame.shape[:2]
    gain=min(WIDTH/w,max_height/h)
    return cv2.resize(frame,(max(1,round(w*gain)),max(1,round(h*gain))),
                      interpolation=cv2.INTER_AREA if gain<1 else cv2.INTER_LINEAR)


def place(canvas,picture,cy,occupied_rows=None):
    h,w=picture.shape[:2]
    top,left=round(cy-h/2),(WIDTH-w)//2
    canvas[top:top+h,left:left+w]=picture
    if occupied_rows is not None:
        occupied_rows.append((top,top+h))


def compose(frame,mode,centers,top=1,focus=.5,content=None,*,occupied_rows=None):
    h,w=frame.shape[:2]
    if w/h<=.57:
        if occupied_rows is not None:
            occupied_rows.append((0,HEIGHT))
        return crop(frame,w/2,h/2,h,WIDTH,HEIGHT)
    picture=frame[:round(h*top)]
    if mode=="track":
        if occupied_rows is not None:
            occupied_rows.append((0,HEIGHT))
        x,y,r=centers[0]
        # Give close-ups headroom. A much smaller face uses the full available image height.
        return crop(picture,x*w,min(y*h+h*.13,picture.shape[0]*.60),min(h*.96,max(h*.62,r*h*3.18)),WIDTH,HEIGHT)
    if mode=="split":
        a,b=centers
        canvas=np.full((HEIGHT,WIDTH,3),(22,24,26),np.uint8)
        division=max(1,min(w-1,round((a[0]+b[0])*w/2)))
        canvas[:596]=crop(picture[:,:division],a[0]*w,a[1]*h+h*.09,h*.7,WIDTH,596)
        canvas[684:]=crop(picture[:,division:],b[0]*w-division,b[1]*h+h*.09,h*.7,WIDTH,596)
        if occupied_rows is not None:
            occupied_rows.extend(((0,596),(684,HEIGHT)))
        return canvas
    if mode=="chart":
        # Keep labels at both edges and use a stable matte behind graphics.
        canvas=np.full((HEIGHT,WIDTH,3),(26,24,23),np.uint8)
        place(canvas,fit(frame,654),526,occupied_rows)
        return canvas
    if mode=="property":
        # A room tour needs both edges of the actual room. The matte also leaves
        # the source free of overlays over doors, windows, and furnishings.
        canvas=np.full((HEIGHT,WIDTH,3),(31,39,37),np.uint8)
        place(canvas,fit(frame,596),575,occupied_rows)
        return canvas
    mini=cv2.resize(frame,(36,64),interpolation=cv2.INTER_AREA)
    blur=cv2.GaussianBlur(mini,(13,13),0)
    canvas=cv2.resize((blur*.68).astype(np.uint8),(WIDTH,HEIGHT),interpolation=cv2.INTER_LINEAR)
    if mode=="fact":
        # Keep a single undistorted presenter below the fact, with room for a separate subtitle.
        x,y,r=centers[0]
        subject=crop(picture,x*w,y*h+h*.085,min(h*.96,max(h*.64,r*h*3.12)),WIDTH,686)
        place(canvas,subject,663,occupied_rows)
    elif mode=="action":
        # A wide action panel fills 41% of the portrait frame. Never discard over 24% horizontally.
        width=min(w,max(2,round(max(w*.76,picture.shape[0]*WIDTH/528))))
        start=max(0,min(w-width,round(focus*w-width/2)))
        place(canvas,fit(picture[:,start:start+width],528),570,occupied_rows)
    elif mode=="screen" and content is not None:
        x,y,r=centers[0]
        left,right=(round(w*value) for value in content)
        place(canvas,fit(frame[:,left:right],510),366,occupied_rows)
        start,stop=(right,w) if left==0 else (0,left)
        presenter=crop(picture[:,start:stop],x*w-start,y*h+h*.055,max(h*.28,h*r*2.4),536,360)
        canvas[681:1041,92:628]=presenter
        if occupied_rows is not None:
            occupied_rows.append((681,1041))
    else:
        place(canvas,fit(frame,654),560,occupied_rows)
    return canvas


def targets(view,previous):
    mode=view.mode
    ranked=sorted(view.faces[:2],key=lambda f:f[0]) if mode=="split" else view.faces[:1]
    count=2 if mode=="split" else 1
    fallback=[(.26,.48,.23),(.74,.48,.23)] if count==2 else [(.5,.45,.23)]
    if len(ranked)!=count:
        return previous if previous is not None and len(previous)==count else np.array(fallback)
    if mode=="track" and previous is not None and len(view.faces)>1:
        near=[f for f in view.faces if f[3]>=view.faces[0][3]*.55]
        ranked=[min(near,key=lambda f:abs(f[0]-previous[0,0]))]
    return np.asarray(ranked)[:,:3]
