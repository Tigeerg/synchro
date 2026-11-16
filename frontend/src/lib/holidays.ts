/**
 * Russian national holidays (fixed dates) for the month calendar. We mark the
 * cell with a soft colour and the holiday's name so it is clear what is being
 * celebrated. Transfers of days off (the official production calendar) are not
 * modelled here.
 */
export interface Holiday {
  month: number // 0-based
  day: number
  /** Short human name shown in the month grid. */
  name: string
  /** Full official name shown in the day view / tooltip. */
  fullName: string
}

export const RU_HOLIDAYS: Holiday[] = [
  { month: 0, day: 1, name: 'Новый год', fullName: 'Новый год' },
  { month: 0, day: 7, name: 'Рождество', fullName: 'Рождество Христово' },
  {
    month: 1,
    day: 23,
    name: 'День защитника',
    fullName: 'День защитника Отечества',
  },
  {
    month: 2,
    day: 8,
    name: 'Женский день',
    fullName: 'Международный женский день',
  },
  { month: 4, day: 1, name: 'Первое мая', fullName: 'Праздник Весны и Труда' },
  { month: 4, day: 9, name: 'День Победы', fullName: 'День Победы' },
  { month: 5, day: 12, name: 'День России', fullName: 'День России' },
  {
    month: 10,
    day: 4,
    name: 'День единства',
    fullName: 'День народного единства',
  },
]

export function holidayFor(date: Date): Holiday | null {
  return (
    RU_HOLIDAYS.find(
      (holiday) => holiday.month === date.getMonth() && holiday.day === date.getDate(),
    ) ?? null
  )
}
