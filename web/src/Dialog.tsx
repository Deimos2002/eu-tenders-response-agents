import { useLayoutEffect, useRef, type ReactNode } from "react";
import { t } from "./text";

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  // A layout effect closes the dialog while it is still in the page, so focus goes back to the button that opened it.
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={ref} aria-label={title} onCancel={onClose}>
      <div className="heading">
        <h2>{title}</h2>
        <button className="quiet" onClick={onClose}>{t("Close")}</button>
      </div>
      {children}
    </dialog>
  );
}
