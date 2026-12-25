'use client';

import { useEffect, useRef, type RefObject } from 'react';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'textarea:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',');

interface UseModalAccessibilityOptions {
  overlayRef: RefObject<HTMLDivElement | null>;
  dialogRef: RefObject<HTMLDivElement | null>;
  active: boolean;
  busy: boolean;
  onEscape: () => void;
}

/**
 * Доступность модального диалога: focus trap, Escape, возврат фокуса,
 * inert/aria-hidden для фоновых элементов и блокировка прокрутки body.
 * Во время busy Escape игнорируется (диалог нельзя закрыть посреди запроса).
 */
export function useModalAccessibility({
  overlayRef,
  dialogRef,
  active,
  busy,
  onEscape,
}: UseModalAccessibilityOptions): void {
  const onEscapeRef = useRef(onEscape);
  const busyRef = useRef(busy);
  onEscapeRef.current = onEscape;
  busyRef.current = busy;

  useEffect(() => {
    if (!active) return;
    const overlay = overlayRef.current;
    const dialog = dialogRef.current;
    if (!overlay || !dialog) return;

    const previousActive =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;

    const siblings = Array.from(document.body.children).filter(
      (el) => el !== overlay
    ) as HTMLElement[];
    const saved = siblings.map((el) => ({
      el,
      inert: el.hasAttribute('inert'),
      ariaHidden: el.getAttribute('aria-hidden'),
    }));
    for (const el of siblings) {
      el.setAttribute('inert', '');
      el.setAttribute('aria-hidden', 'true');
    }

    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    dialog.focus();

    const getFocusable = (): HTMLElement[] =>
      Array.from(dialog.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
        (el) => !el.hasAttribute('disabled') && el.tabIndex !== -1
      );

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        if (busyRef.current) return;
        event.preventDefault();
        onEscapeRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const focusable = getFocusable();
      if (focusable.length === 0) {
        event.preventDefault();
        dialog.focus();
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const active = document.activeElement;
      if (event.shiftKey) {
        if (active === first || !dialog.contains(active)) {
          event.preventDefault();
          last.focus();
        }
      } else if (active === last || !dialog.contains(active)) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      for (const item of saved) {
        if (item.inert) item.el.setAttribute('inert', '');
        else item.el.removeAttribute('inert');
        if (item.ariaHidden !== null) {
          item.el.setAttribute('aria-hidden', item.ariaHidden);
        } else {
          item.el.removeAttribute('aria-hidden');
        }
      }
      document.body.style.overflow = previousOverflow;
      if (previousActive && previousActive.isConnected) {
        previousActive.focus();
      }
    };
  }, [active, overlayRef, dialogRef]);
}
