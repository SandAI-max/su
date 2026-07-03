import { getUserScopedKey } from './settingsService';

export interface WrongQuestion {
  id: string;
  question: string;
  answer: string;
  agent: string;
  agentKey: string;
  time: string;
}

const STORAGE_BASE_KEY = 'tutor_wrong_questions';

function key() { return getUserScopedKey(STORAGE_BASE_KEY); }

export function getWrongQuestions(): WrongQuestion[] {
  try {
    const raw = localStorage.getItem(key());
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

export function saveWrongQuestion(item: WrongQuestion): void {
  const questions = getWrongQuestions();
  questions.unshift(item);
  localStorage.setItem(key(), JSON.stringify(questions));
}

export function deleteWrongQuestion(id: string): void {
  const questions = getWrongQuestions().filter(q => q.id !== id);
  localStorage.setItem(key(), JSON.stringify(questions));
}

export function clearWrongQuestions(): void {
  localStorage.setItem(key(), JSON.stringify([]));
}
