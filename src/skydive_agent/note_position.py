"""Choose a stable rectangle from visual density and protected screen regions."""
import io
import math

import numpy as np
from PIL import Image


def occupancy(frame):
    """Small integral map from an already captured frame. No additional capture or upload."""
    if not frame:
        return None
    try:
        with Image.open(io.BytesIO(frame.jpeg_bytes)) as im:
            im.draft("RGB", (320,180))
            rgb = np.asarray(im.convert("RGB").resize((320,180),Image.Resampling.BOX),dtype=np.int16)
    except (OSError, ValueError):
        return None
    # Local contrast penalizes text, icons and outlines. Color also detects solid buttons.
    dx = np.abs(np.diff(rgb,axis=1,prepend=rgb[:,:1])).max(axis=2)
    dy = np.abs(np.diff(rgb,axis=0,prepend=rgb[:1])).max(axis=2)
    cost = np.minimum(1.,np.maximum(dx,dy)/25.) + .55*(np.ptp(rgb,axis=2)>75)
    return np.pad(cost.cumsum(0).cumsum(1),((1,0),(1,0)))


def location(screen, size, sp, density=None, near=None, avoid=()):
    sw,sh = screen
    w,h = size
    left,top = min(sp(12),max(0,sw-w)), min(sp(76),max(0,sh-h))
    right,bottom = max(left,sw-w-sp(12)), max(top,sh-h-sp(60))
    xs = {round(left+(right-left)*i/12) for i in range(13)}
    ys = {round(top+(bottom-top)*i/10) for i in range(11)}
    protected = list(avoid)
    gap = sp(10)
    if near:
        a,b,r,d = (round(n*v) for n,v in zip(near,(sw,sh,sw,sh)))
        protected.append((a-gap,b-gap,r+gap,d+gap))
        xs.update((a-w-gap,r+gap,(a+r-w)//2))
        ys.update((b-h-gap,d+gap,(b+d-h)//2))
    def score(pos):
        x,y = pos
        overlap = sum(max(0,min(x+w,r1)-max(x,l1))*max(0,min(y+h,b1)-max(y,t1))
                      for l1,t1,r1,b1 in protected)
        cost = 0.
        if density is not None:
            i,j = int(320*x/sw),int(180*y/sh)
            k,l = min(320,math.ceil(320*(x+w)/sw)),min(180,math.ceil(180*(y+h)/sh))
            cost = (density[l,k]-density[j,k]-density[l,i]+density[j,i])/max(1,(l-j)*(k-i))
        if near:
            dx = max(0,a-x-w,x-r)
            dy = max(0,b-y-h,y-d)
            dist = math.hypot(dx,dy) + .25*math.hypot(x+w/2-(a+r)/2,y+h/2-(b+d)/2)
            cost += .48*dist/math.hypot(sw,sh)
        else:
            # Prefer a margin over the central reading area on an otherwise blank page.
            cost += .035*((right-x)/sw+(bottom-y)/sh)
        return overlap,round(cost,6),-y,-x
    return min(((x,y) for x in xs if left<=x<=right for y in ys if top<=y<=bottom), key=score)


def place(client, size, density, near):
    sp = client._sp
    avoid = []
    bar = getattr(client,"companion",None)
    if bar:
        w,h,x,y = bar.geometry
        avoid.append((x,y,x+w,y+h))
        if bar.popup.visible:
            x,y = bar.popup.xy
            w,h = bar.popup.size
            avoid.append((x,y,x+w,y+h))
        x,y = client.root.winfo_pointerxy()
        avoid.append((x-sp(55),y-sp(30),x+sp(55),y+sp(30)))
        if client._cursor_expiry:
            x,y = client._cursor_target
            avoid.append((x-sp(65),y-sp(36),x+sp(65),y+sp(36)))
    return location((client.screen_w,client.screen_h),size,sp,density,near,avoid)
