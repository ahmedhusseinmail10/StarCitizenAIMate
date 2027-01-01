"""Window-scoped Windows Graphics Capture reference, local raw pipe only."""
from collections import deque
import shutil, subprocess, threading, time
from PIL import Image

class WindowReference:
    def __init__(self,hwnd,client,rect,monitor=False,*,output_size=None):
        x,y,w,h=rect;cx,cy,cw,ch=client
        self.rect=rect;self.frames=deque(maxlen=4);self.error=None
        self.size=output_size or (w,h)
        self.lock=threading.Lock();self.closed=False;self.seq=0;self.used=0
        binary=shutil.which("ffmpeg")
        if binary is None:raise RuntimeError("Existing FFmpeg with gfxcapture is required")
        # Crop in client coordinates. No files, audio, remote source or monitor capture.
        selector=f"hwnd={hwnd}" if not monitor else "monitor_idx=0"
        graph=(f"gfxcapture={selector}:capture_cursor=0:max_framerate=20,"
               f"hwdownload,format=bgra,crop={w}:{h}:{x-cx}:{y-cy}")
        if output_size is not None:
            if monitor or min(self.size)<=0 or self.size[0]>w or self.size[1]>h:
                raise ValueError("Invalid game window capture size")
            # Crop in native client coordinates before scaling in the capture
            # filter. This avoids transferring the full 4K raster through the pipe.
            graph=(f"gfxcapture={selector}:capture_cursor=0:max_framerate=20:"
                   f"crop_left={x-cx}:crop_top={y-cy}:crop_right={cx+cw-x-w}:crop_bottom={cy+ch-y-h}:"
                   f"width={self.size[0]}:height={self.size[1]}:resize_mode=scale,hwdownload,format=bgra")
        self.proc=subprocess.Popen([binary,"-nostdin","-hide_banner","-loglevel","error","-f","lavfi","-i",graph,
                    "-an","-fps_mode","passthrough","-threads","1","-c:v","rawvideo","-pix_fmt","bgra",
                    "-f","rawvideo","pipe:1"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW)
        def read():
            try:
                length=self.size[0]*self.size[1]*4
                while not self.closed:
                    raw=self.proc.stdout.read(length)
                    if len(raw)!=length:raise RuntimeError("Window capture pipe ended")
                    rgb=Image.frombytes("RGB",self.size,raw,"raw","BGRX").tobytes()
                    with self.lock:
                        self.seq+=1
                        self.frames.append((self.seq,time.monotonic(),rgb))
            except Exception as e:self.error=str(e)
        self.thread=threading.Thread(target=read,daemon=True);self.thread.start()
    def match(self,samples):
        if self.error:raise RuntimeError(self.error)
        with self.lock:refs=list(self.frames)
        now=time.monotonic()
        for stamp,image,data in reversed(samples):
            if now-stamp>=.33:continue
            for seq,arrival,ref in reversed(refs):
                if seq>self.used and now-arrival<.33 and data==ref:
                    self.used=seq
                    return stamp,image
        return None
    def close(self):
        self.closed=True
        if self.proc.poll() is None:self.proc.terminate()
        self.proc.wait(timeout=3);self.thread.join(timeout=2)
        self.proc.stdout.close()
