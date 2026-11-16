/**
 * Russian national holidays (fixed dates) for the month calendar. We mark the
 * cell with a soft colour and a short label; moved/weekend transfers of days
 * off are not modelled (that would need the official production calendar).
 */
export interface Holiday {
  month: number // 0-based
  day: number
  label: string
}

export const RU_HOLIDAYS: Holiday[] = [
  { month: 0, day: 1, label: 'Новый год' },
  { month: 0, day: 7, label: 'Рождество' },
  { month: 1, day: 23, label: '23 фев' },
  { month: 2, day: 8, label: '8 мар' },
  { month: 4, day: 1, label: '1 мая' },
  { month: 4, day: 9, label: '9 мая' },
  { month: 5, day: 12, label: '12 июн' },
  { month: 10, day: 4, label: '4 ноя' },
]

export function holidayFor(date: Date): Holiday | null {
  return (
    RU_HOLIDAYS.find(
      (holiday) => holiday.month === date.getMonth() && holiday.day === date.getDate(),
    ) ?? null
  )
}
