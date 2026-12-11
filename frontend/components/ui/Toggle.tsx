// 켜기·끄기 스위치 — 40×22 트랙(켜짐 accent·꺼짐 bg-active)과 16px 흰 손잡이가 200ms로 움직인다
export default function Toggle({ checked, onChange, label, disabled }: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative flex-none w-10 h-[22px] rounded-[11px] transition-colors duration-200 disabled:opacity-50 disabled:cursor-not-allowed ${
        checked ? "bg-accent" : "bg-active"
      }`}
    >
      <span
        aria-hidden="true"
        className={`absolute top-[3px] left-[3px] size-4 rounded-full bg-white transition-transform duration-200 ${checked ? "translate-x-[18px]" : ""}`}
      />
    </button>
  );
}
