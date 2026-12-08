/**
 * Date formatting and subscription expiration helpers.
 */

export const parseUtcDate = (dateInput: string | Date): Date => {
  if (dateInput instanceof Date) return dateInput;
  const trimmed = dateInput.trim();
  const hasTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(trimmed);
  return new Date(hasTimezone ? trimmed : `${trimmed}Z`);
};

/**
 * Formats a date string or Date object strictly as DD/MM/YYYY.
 */
export const formatDateDDMMYYYY = (dateInput?: string | Date | null): string => {
  if (!dateInput) return '';
  const date = parseUtcDate(dateInput);
  if (Number.isNaN(date.getTime())) return '';
  const day = String(date.getDate()).padStart(2, '0');
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const year = date.getFullYear();
  return `${day}/${month}/${year}`;
};

export const isPlanExpired = (planExpiresAt?: string | Date | null): boolean => {
  if (!planExpiresAt) return false;
  const date = parseUtcDate(planExpiresAt);
  if (Number.isNaN(date.getTime())) return false;
  return date.getTime() <= Date.now();
};
