"""Track a talking subject in landscape footage; preserve the whole frame for diagrams."""
from contextlib import contextmanager
import io
import math
import subprocess

import numpy as np
from PIL import Image
import media
from clip_selection import phrases
from caption_alignment import caption_slices, recognition
from portrait import WIDTH, HEIGHT, FPS, cv2, encoder, make_subtitles


def captions(path, rows, begin, end, folder, has_audio):
    if not rows and has_audio:
        clip=folder/"analysis.wav"
        media.ff(["-v","error","-ss",begin,"-i",path,"-t",end-begin,"-vn","-ac","1","-ar","16000",clip])
        extracted=media.transcribe(clip,{"audio":True,"duration":end-begin},lambda _:None)
        rows=[dict(r,start=begin+r["start"],end=begin+r["end"]) for r in extracted]
        clip.unlink()
    cues=[]
    if any(row.get("phrase_translations") for row in rows):
        rows = [cue for row in rows for cue in (phrases([row]) if row.get("phrase_translations") else [row])]
    for row in rows:
        if row["end"]<=begin or row["start"]>=end:continue
        if row.get("translation"):
            cues.append(dict(start=max(begin,row["start"])-begin,end=min(end,row["end"])-begin,
                             text=row["text"],translation=row["translation"]))
            continue
        text=row["text"].strip()
        span=row["end"]-row["start"]
        if not text:continue
        times=np.linspace(0,span,len(text)+1)
        if has_audio and len(text)>22 and 3<span<=35:
            raw=subprocess.check_output([media.FF,"-v","error","-ss",str(row["start"]),"-i",str(path),
                "-t",str(span),"-vn","-ac","1","-ar","16000","-f","f32le","pipe:1"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if raw:times=recognition(text,np.frombuffer(raw,"<f4"),16000)
        for a,b in caption_slices(text):
            start=max(begin,row["start"]+times[a])
            stop=min(end,row["start"]+times[b])
            if start<stop:
                cues.append(dict(start=start-begin,end=stop-begin,text=text[a:b]))
    return cues


def layout_wh(path,begin):
    buf=subprocess.check_output([media.FF,"-v","error","-ss",str(begin),"-i",str(path),
        "-frames:v","1","-vf","scale=240:240:force_original_aspect_ratio=decrease:reset_sar=1",
        "-c:v","png","-f","image2pipe","pipe:1"],timeout=30,creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with Image.open(io.BytesIO(buf)) as im:
        ratio=im.width/im.height
    if ratio>=1:return 1280,max(2,2*round(640/ratio))
    return max(2,2*round(640*ratio)),1280


@contextmanager
def decoder(path,begin,length,w,h,*,fps=FPS):
    cmd=[media.FF,"-nostdin","-v","error","-ss",str(begin),"-i",str(path),"-t",str(length),
         "-an","-vf",f"fps={fps},scale={w}:{h}","-threads","2","-pix_fmt","bgr24","-f","rawvideo","pipe:1"]
    proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        yield proc.stdout
        if proc.wait(timeout=30):raise ValueError("解码原片时中断。")
    finally:
        if proc.poll() is None:proc.kill()
        proc.wait();proc.stdout.close()


class SubjectTracker:
    def __init__(self):
        model=media.MODEL_ROOT/"face-yunet"/"face_detection_yunet_2023mar.onnx"
        self.net=cv2.FaceDetectorYN.create(str(model),"",(320,320),.77,.3,200)
        self.target=None
        self.misses=0

    def locate(self, frame, cut, crop_width):
        h,w=frame.shape[:2]
        dw=416
        dh=max(32,round(h*dw/w/32)*32)
        small=cv2.resize(frame,(dw,dh),interpolation=cv2.INTER_AREA)
        self.net.setInputSize((dw,dh))
        _,boxes=self.net.detect(small)
        if cut:self.target=None
        if boxes is None:
            self.misses+=1
            if self.misses>=2 or cut:self.target=None
            return self.target
        self.misses=0
        # Tiny faces embedded in charts and screenshots are usually figures, not presenters.
        faces=[((float(r[0])+.5*r[2])*w/dw,float(r[2]*r[3])) for r in boxes if r[3]/dh>.145]
        if not faces:
            self.target=None
            return None
        faces.sort(key=lambda x:x[1],reverse=True)
        if len(faces)>1 and faces[1][1]>.65*faces[0][1] and abs(faces[1][0]-faces[0][0])>crop_width*.75:
            self.target=None
            return None
        if self.target is None:self.target=faces[0][0]
        else:
            near=[f for f in faces if f[1]>=faces[0][1]*.42]
            self.target=min(near,key=lambda f:abs(f[0]-self.target))[0]
        return self.target


def whole_frame(frame):
    h,w=frame.shape[:2]
    ratio=min(WIDTH/w,HEIGHT/h)
    size=(max(1,round(w*ratio)),max(1,round(h*ratio)))
    image=cv2.resize(frame,size)
    blur=cv2.GaussianBlur(cv2.resize(frame,(48,80)),(15,15),0)
    canvas=cv2.resize((blur*.43).astype(np.uint8),(WIDTH,HEIGHT))
    y=(HEIGHT-size[1])//2;x=(WIDTH-size[0])//2
    canvas[y:y+size[1],x:x+size[0]]=image
    return canvas


def embedded_caption_top(path,begin,duration):
    """Find a recurring centered line of high-contrast glyphs near the bottom of the source."""
    w,h=416,240
    raw=subprocess.check_output([media.FF,"-v","error","-ss",str(begin),"-i",str(path),"-t",str(duration),
        "-vf",f"fps=1/{max(1,round(duration/8))},scale={w}:{h}","-an","-pix_fmt","gray","-f","rawvideo","-"],
        timeout=120,creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    frames=np.frombuffer(raw,np.uint8).reshape(-1,h,w)
    tops=[]
    for gray in frames:
        roi=gray[round(h*.70):round(h*.98),int(w*.1):int(w*.9)]
        edge=cv2.subtract(roi,cv2.erode(roi,np.ones((5,5),np.uint8)))
        mask=((edge>68)&(roi>176)).astype(np.uint8)
        _,_,stats,_=cv2.connectedComponentsWithStats(mask)
        chars=[(x,y,cw,ch) for x,y,cw,ch,area in stats[1:] if 2<=cw<=24 and 4<=ch<=24 and area>=7]
        best=[]
        for _,y,_,ch in chars:
            line=[r for r in chars if abs((r[1]+r[3]/2)-(y+ch/2))<4]
            if len(line)>len(best):best=line
        if len(best)>=5:
            left=min(r[0] for r in best);right=max(r[0]+r[2] for r in best)
            if right-left>.13*w and abs((left+right)/2-roi.shape[1]/2)<w*.18:
                tops.append((round(h*.70)+float(np.percentile([r[1] for r in best],15))-4)/h)
    if len(tops)>=max(2,len(frames)*.45) and np.percentile(tops,75)-np.percentile(tops,25)<.045:
        return float(np.clip(np.median(tops),.70,.95))
    return 1.0


def render(path, source_rows, begin, end, folder, report, has_audio, subtitle=None):
    w,h=layout_wh(path,begin)
    report("对齐跟拍选段字幕")
    cues=subtitle if subtitle is not None else captions(path,source_rows,begin,end,folder,has_audio)
    make_subtitles(folder,cues)
    tracker=SubjectTracker()
    # Leave captions their own safe area. Trim old burned-in lines only for a tight face shot.
    top=embedded_caption_top(path,begin,end-begin) if cues else 1.
    picture_height=976 if cues else HEIGHT
    source_height=round(h*top)
    crop=min(w,round(source_height*WIDTH/picture_height))
    target,center,last=None,None,None
    counts={"tracked_frames":0,"whole_frames":0}
    fpsize=w*h*3
    i=0
    with decoder(path,begin,end-begin,w,h) as stream, encoder(folder,["-ss",begin,"-t",end-begin,"-i",path]) as output:
        while True:
            raw=stream.read(fpsize)
            if not raw:break
            if len(raw)!=fpsize:raise ValueError("原片帧数据不完整。")
            frame=np.frombuffer(raw,np.uint8).reshape(h,w,3)
            thumb=cv2.resize(frame,(40,26),interpolation=cv2.INTER_AREA)
            cut=last is None or cv2.absdiff(last,thumb).mean()>33
            last=thumb
            if crop<w-2 and (cut or i%5==0):
                target=tracker.locate(frame,cut,crop)
            if cut or center is None:center=target
            if target is not None and center is not None:
                center+=float(np.clip((target-center)*.19,-w*.025,w*.025))
                left=int(np.clip(center-crop/2,0,w-crop))
                if picture_height==HEIGHT:
                    canvas=cv2.resize(frame[:source_height,left:left+crop],(WIDTH,HEIGHT))
                else:
                    canvas=np.full((HEIGHT,WIDTH,3),(43,48,35),np.uint8)
                    canvas[:picture_height]=cv2.resize(frame[:source_height,left:left+crop],(WIDTH,picture_height))
                counts["tracked_frames"]+=1
            else:
                center=None;canvas=whole_frame(frame);counts["whole_frames"]+=1
            output.write(canvas.tobytes());i+=1
            if i%(FPS*2)==0:report(f"人物跟拍与构图 · {min(99,round(100*i/(FPS*(end-begin))))}%")
    if i==0:raise ValueError("选取的时间范围内没有画面。")
    (folder/"caption.ass").unlink()
    return dict(duration=round(i/FPS,2),cues=len(cues),framing="track",embedded_caption_band=round(top,3),**counts)
