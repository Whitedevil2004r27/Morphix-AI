import React, { useEffect, useRef } from "react";
export const portraits = ["/original.webp", "/hero.webp", "/result.webp"];
export default function Face({
  mode = 1,
  turn = 0,
  paused = false,
  wire = false,
  split = -1,
}) {
  const host = useRef(),
    config = useRef();
  config.current = { mode, turn, paused, wire, split };
  useEffect(() => {
    let el = host.current,
      dispose,
      dead = false;
    import("./scene.js")
      .then(({ mount }) => {
        if (!dead) dispose = mount(el, config, portraits);
      })
      .catch(() => {});
    return () => {
      dead = true;
      dispose?.();
    };
  }, []);
  return (
    <div
      className="face"
      ref={host}
      role="img"
      aria-label="Interactive synthetic portrait"
      style={{ backgroundImage: "url(" + portraits[Math.round(mode)] + ")" }}
    >
      {split >= 0 && (
        <img
          src={portraits[0]}
          style={{ clipPath: "inset(0 " + (100 - split) + "% 0 0)" }}
        />
      )}
    </div>
  );
}
