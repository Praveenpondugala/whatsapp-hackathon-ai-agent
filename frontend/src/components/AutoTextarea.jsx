import { forwardRef, useImperativeHandle, useLayoutEffect, useRef } from "react";

/** A textarea that grows to show all of its text, so it never scrolls. `singleLine` blocks Enter
 * (and turns pasted line breaks into spaces) for values that must stay on one line, like options. */
const AutoTextarea = forwardRef(function AutoTextarea({ value, onChange, singleLine = false, className = "", ...props }, outer) {
  const ref = useRef(null);
  useImperativeHandle(outer, () => ref.current);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const fit = () => {
      el.style.height = "auto";
      el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`; // include borders
    };
    fit();
    const ro = new ResizeObserver(fit); // re-fit when the width changes (window resize, preview toggled)
    ro.observe(el);
    return () => ro.disconnect();
  }, [value]);
  return (
    <textarea
      ref={ref}
      rows={1}
      className={`autogrow ${className}`}
      value={value}
      onChange={singleLine ? (e) => onChange({ ...e, target: { ...e.target, value: e.target.value.replace(/\r?\n/g, " ") } }) : onChange}
      onKeyDown={singleLine ? (e) => e.key === "Enter" && e.preventDefault() : undefined}
      {...props}
    />
  );
});

export default AutoTextarea;
