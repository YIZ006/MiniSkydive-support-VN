"""Click-through Windows reply subtitles, kept separate from speech hypotheses."""
import math
from collections import deque

from PIL import Image, ImageDraw, ImageChops

from .note_position import place
from .windows_surface import CaptionFont, Surface, display_text, mask, shade, smooth, wrap_lines


def pages(text, sp, screen_width, screen_height=None):
    font = CaptionFont(sp(21), True)
    cap = max(sp(20), min(sp(480), screen_width-sp(88)))
    body = display_text(text).expandtabs(4)
    lines = [line for _, line in wrap_lines(body, font, cap)]
    limit = 6
    if screen_height:
        row = sum(font.primary.getmetrics()) + sp(10)
        limit = max(1,min(18,(screen_height-sp(180))//row))
        # Stay compact for short notes. Widen only if needed to avoid a page break.
        if len(lines)>min(6,limit):
            cap = min(sp(820), max(cap, int(screen_width*.46)))
            lines = [line for _, line in wrap_lines(body,font,cap)]
    return [lines[i:i+limit] for i in range(0,len(lines),limit)]


class Lines:
    """Fixed line breaks and baselines, variable right edge and a soft text reveal."""
    fade = .20

    def __init__(self, lines, sp, badge=""):
        self.pad = pad = sp(8)
        self.inset = sp(8)
        self.feather = sp(11)
        self.layers = []
        top = 0
        self.enter = 0.
        font = CaptionFont(sp(21), True)
        for index, line in enumerate(lines + ([badge] if badge else [])):
            text = line.rstrip()
            if not text:
                top += sp(10)
                continue
            small = index == len(lines)
            f = CaptionFont(sp(14), True) if small else font
            ascent, descent = f.primary.getmetrics()
            height = ascent + descent + sp(6)
            width = math.ceil(f.getlength(text))
            glyphs = Image.new("RGBA",(width+sp(4),height))
            draw = ImageDraw.Draw(glyphs)
            x = 0
            for selected, run in f.runs(text):
                draw.text((round(x),sp(3)+ascent),run,font=selected,anchor="ls",
                          fill="#ffffff")
                x += selected.getlength(run)
            duration = .15 if small else max(.18, min(1.15, width/sp(455)))
            self.layers.append((self.enter, duration, top, width, glyphs))
            self.enter += duration + .055
            top += height+sp(4)
        # A single bounded sweep for the whole message, independent of reading time.
        if self.enter > .46:
            factor = .46/self.enter
            self.layers = [(t*factor,d*factor,y,w,g) for t,d,y,w,g in self.layers]
            self.enter = .46
        self.size = (max((row[3] for row in self.layers),default=1)+2*(self.inset+pad), top+2*pad)
        self.complete = Image.new("RGBA",self.size)
        self.finished = 0

    def _strip(self, row, t):
        _,_,top,width,glyphs = row
        pad, inset = self.pad,self.inset
        h = glyphs.height
        # A steady sweep with eased ends. Only the reveal mask moves, never the text.
        fraction = .72*t + .28*smooth(t)
        edge = round((width+self.feather+4)*fraction)
        w = 2*inset + min(width,edge)
        radius = min(inset-1,h//2)
        layer = shade(w,h,pad,radius).copy()
        bg = Image.new("RGBA",(w,h),"#000000")
        bg.putalpha(mask(w,h,radius))
        layer.alpha_composite(bg,(pad,pad))
        if t < 1 and edge > 0:
            ink = glyphs.crop((0,0,min(glyphs.width,edge),h))
            ramp = Image.new("L",(ink.width,1))
            ramp.putdata([min(255,round(255*(edge-i)/self.feather)) for i in range(ink.width)])
            ink.putalpha(ImageChops.multiply(ink.getchannel("A"),ramp.resize(ink.size)))
        else:
            ink = glyphs
        layer.alpha_composite(ink,(pad+inset,pad))
        if t < .25:
            opacity = smooth(t*4)
            layer.putalpha(layer.getchannel("A").point(lambda a:a*opacity))
        return layer

    def frame(self, elapsed, left):
        # The animation clock is monotonic. Completed lines are composited once.
        while self.finished < len(self.layers):
            row = self.layers[self.finished]
            start, duration, top, _, _ = row
            if elapsed < start+duration:
                break
            self.complete.alpha_composite(self._strip(row,1.),(0,top))
            self.finished += 1
        image = self.complete.copy()
        if self.finished < len(self.layers):
            row = self.layers[self.finished]
            start, duration, top, _, _ = row
            if elapsed > start:
                image.alpha_composite(self._strip(row,(elapsed-start)/duration),(0,top))
        if left < self.fade:
            alpha = smooth(left/self.fade)
            image.putalpha(image.getchannel("A").point(lambda a:a*alpha))
        return image


class Notes:
    def __init__(self, client):
        self.client = client
        self.surface = Surface(client.root)
        self.art = None
        self.animating = self.settled = False
        self.last = ""
        self.queue = deque()
        self.last_context = (None,None)
        self.until = self.busy_since = self.remind = 0
        self.progress = False

    def add(self, text, remember=True, *, density=None, near=None):
        text = display_text(text).strip()
        if not text:
            return
        if not (isinstance(near,(list,tuple)) and len(near)==4 and
                all(type(v) in (int,float) and 0<=v<=1 for v in near) and near[0]<near[2] and near[1]<near[3]):
            near = None
        if remember:
            self.last = text
            self.last_context = density, near
        if self.progress:
            self.until = 0
        self.queue.append((text,density,near))

    def hide(self):
        self.art = None
        self.animating = False
        self.queue.clear()
        self.until = 0
        self.surface.hide()

    def clear(self):
        self.hide()
        self.last = ""
        self.last_context = (None,None)

    def replay(self):
        if self.last:
            self.queue.appendleft((self.last,*self.last_context))
            self.until = 0

    def tick(self, now):
        c, sp = self.client, self.client._sp
        if c.task_active:
            if not self.busy_since:
                self.busy_since, self.remind = now, now+6
        else:
            self.busy_since = 0
            if self.progress:
                self.until = 0
        if now < self.until:
            self._paint(now)
            return
        density = near = None
        if self.queue:
            self.progress = False
            item = self.queue.popleft()
            if isinstance(item[0], str):
                text,density,near = item
                chunks = pages(text,sp,c.screen_w,c.screen_h)
                self.queue.extendleft(reversed([(lines,i+1,len(chunks),density,near)
                                                for i,lines in enumerate(chunks)]))
                item = self.queue.popleft()
            lines, number, count, density, near = item
            badge = f"{number} / {count}" if count > 1 else ""
            self.until = now + max(6, min(45, sum(map(len, lines))/18))
        elif self.busy_since and now >= self.remind:
            self.progress = True
            self.remind, self.until = now+18, now+4
            badge = ""
            message = {"planning":"Đang lập kế hoạch…", "tool":"Đang chờ công cụ…",
                       "search":"Đang tìm thông tin…"}.get(c.status_label.lower(),"Đang xử lý yêu cầu…")
            lines = [message + f"  {int(now-self.busy_since)} giây", "Nhấn Esc để dừng."]
        else:
            self.art = None
            self.animating = False
            if self.surface.visible:
                self.surface.hide()
            return
        self.art = Lines(lines, sp, badge)
        self.pos = place(c,self.art.size,density,near)
        self.started = now
        self.until += self.art.enter
        self.settled = False
        self._paint(now)

    def _paint(self, now):
        elapsed, left = now-self.started, self.until-now
        self.animating = elapsed < self.art.enter or left < self.art.fade
        c = self.client
        width, height = self.art.size
        pos = (min(self.pos[0],max(0,c.screen_w-width)), min(self.pos[1],max(0,c.screen_h-height)))
        if self.settled and not self.animating and self.surface.xy == pos:
            return
        self.surface.paint(self.art.frame(elapsed,left), *pos)
        self.settled = not self.animating
