import "@testing-library/jest-dom/vitest";
import { vi } from "vitest";

class RO { observe() {} unobserve() {} disconnect() {} }
(globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = RO;
if (!("DOMMatrixReadOnly" in globalThis)) {
  class M { m22 = 1; a = 1; d = 1; e = 0; f = 0; constructor(_t?: string) {} }
  (globalThis as unknown as { DOMMatrixReadOnly: unknown }).DOMMatrixReadOnly = M;
}
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: vi.fn().mockImplementation((q: string) => ({ matches: false, media: q, onchange: null, addListener: vi.fn(), removeListener: vi.fn(),
    addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn() })),
});
Element.prototype.scrollIntoView = vi.fn();
