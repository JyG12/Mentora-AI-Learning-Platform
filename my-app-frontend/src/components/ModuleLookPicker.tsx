import { textOn } from '../lib/eventColors'
import { MODULE_COLORS, MODULE_ICONS, ModuleIcon } from './moduleIcons'
import './ModuleLookPicker.css'

export type ModuleLook = { color: string; icon: string }

/** A module's colour and icon, picked from the app's own sets, with a preview. */
export default function ModuleLookPicker({
  look,
  onChange,
  code,
  disabled,
}: {
  look: ModuleLook
  onChange: (look: ModuleLook) => void
  /** Shown on the preview tile's label. */
  code?: string
  disabled?: boolean
}) {
  const ink = textOn(look.color)
  return (
    <div className="look-pick">
      <div className="look-preview" aria-hidden="true">
        <span className="look-tile" style={{ background: look.color, color: ink }}>
          <ModuleIcon name={look.icon} width={26} height={26} />
        </span>
        {code && <strong>{code}</strong>}
      </div>

      <label className="lbl flush">Colour</label>
      <div className="color-pick" role="radiogroup" aria-label="Module colour">
        <div className="color-row">
          {MODULE_COLORS.map((hex) => (
            <label key={hex} className="swatch" title={hex} style={{ background: hex }}>
              <input
                type="radio"
                name="module-color"
                checked={look.color.toLowerCase() === hex}
                onChange={() => onChange({ ...look, color: hex })}
                disabled={disabled}
                aria-label={hex}
              />
            </label>
          ))}
        </div>
      </div>

      <label className="lbl">Icon</label>
      <div className="look-icons" role="radiogroup" aria-label="Module icon">
        {MODULE_ICONS.map(({ id, label, Icon }) => (
          <label key={id} className={`look-icon${look.icon === id ? ' on' : ''}`} title={label}>
            <input
              type="radio"
              name="module-icon"
              checked={look.icon === id}
              onChange={() => onChange({ ...look, icon: id })}
              disabled={disabled}
              aria-label={label}
            />
            <Icon width={20} height={20} />
          </label>
        ))}
      </div>
    </div>
  )
}
