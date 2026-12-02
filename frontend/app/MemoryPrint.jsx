"use client";

import { useEffect, useRef } from "react";

// Closed rings on a twisted torus, projected onto the chat's reading surface.
export default function MemoryPrint() {
  const ref = useRef(null);
  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const points = [];
    for (let ring = 0; ring < 40; ring++) {
      const u = ring * Math.PI / 20;
      for (let i = 0; i < 76; i++) {
        const v = i * Math.PI / 38;
        const radius = 1 + .34 * Math.cos(v) + .11 * Math.sin(3*u);
        points.push([radius*Math.cos(u), radius*Math.sin(u), .45*Math.sin(v)+.26*Math.sin(2*u)]);
      }
    }
    let frame, start, previous = -100;
    const draw = (now) => {
      if (start === undefined) start = now;
      if (now - previous >= 32 || reduced.matches) {
        previous = now;
        const angle = reduced.matches ? .35 : .35 + .35*Math.sin((now-start)/6500);
        const ca=Math.cos(angle), sa=Math.sin(angle);
        ctx.clearRect(0,0,400,210);
        for (const [x,y,z] of points) {
          const a=x*ca-y*sa, b=x*sa+y*ca;
          const depth=(b+1.5)/3;
          ctx.fillStyle = `rgba(54,65,184,${.2+.65*depth})`;
          ctx.beginPath();
          ctx.arc(200+88*a+14*b,106+30*b+65*z-15*a,.82+.45*depth,0,Math.PI*2);
          ctx.fill();
        }
      }
      if (!reduced.matches && !document.hidden) frame=requestAnimationFrame(draw);
    };
    const restart = () => {cancelAnimationFrame(frame); if (!document.hidden) draw(performance.now());};
    restart();
    reduced.addEventListener("change",restart);
    document.addEventListener("visibilitychange",restart);
    return () => {cancelAnimationFrame(frame); reduced.removeEventListener("change",restart); document.removeEventListener("visibilitychange",restart);};
  }, []);
  return <canvas className="memory-print" ref={ref} width="400" height="210" aria-hidden="true" />;
}
