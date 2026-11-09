// A shared visible-time clock: hiding the page freezes it without skipping
// choreography when it returns. Large stalls never teleport the characters.
export class AnimationClock {
  constructor(){this.elapsed=0;this.previous=null;this.lastPaint=-Infinity;}
  reset(){this.elapsed=0;this.previous=null;this.lastPaint=-Infinity;}
  pause(){this.previous=null;}
  step(now,rate=30){
    if(this.previous!==null)this.elapsed+=Math.min(100,Math.max(0,now-this.previous));
    this.previous=now;
    if(this.elapsed-this.lastPaint<1000/rate-1)return false;
    this.lastPaint=this.elapsed;return true;
  }
}
