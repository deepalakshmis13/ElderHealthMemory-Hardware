import { useEffect, useRef, useState } from 'react';
import Button from '../Button';

/**
 * A guided breathing exercise: a slowly growing / shrinking circle with large words.
 * Honours "reduce motion": the circle then stays still and only the words change.
 */
export default function BreathingExercise({ exercises, onComplete }) {
  const [chosen, setChosen] = useState(exercises[0]?.id);
  const [run, setRun] = useState(null); // { round, step, left }
  const timer = useRef(null);
  const ex = exercises.find((x) => x.id === chosen) || exercises[0];

  useEffect(() => () => clearInterval(timer.current), []);

  function begin() {
    clearInterval(timer.current);
    let state = { round: 1, step: 0, left: ex.steps[0].seconds };
    setRun(state);
    const startedAt = Date.now();
    timer.current = setInterval(() => {
      let { round, step, left } = state;
      left -= 1;
      if (left <= 0) {
        step += 1;
        if (step >= ex.steps.length) {
          step = 0;
          round += 1;
        }
        if (round > ex.rounds) {
          clearInterval(timer.current);
          setRun({ done: true });
          onComplete?.(Math.round((Date.now() - startedAt) / 1000));
          return;
        }
        left = ex.steps[step].seconds;
      }
      state = { round, step, left };
      setRun(state);
    }, 1000);
  }

  function stopEarly() {
    clearInterval(timer.current);
    setRun(null);
  }

  if (!ex) return null;
  const step = run && !run.done ? ex.steps[run.step] : null;
  const big = step && step.label.toLowerCase().includes('in');
  const hold = step && step.label.toLowerCase().includes('hold');

  return (
    <div className="space-y-4">
      {!run && (
        <>
          <fieldset className="flex flex-wrap gap-3">
            <legend className="sr-only">Choose an exercise</legend>
            {exercises.map((x) => (
              <label key={x.id} className={`cursor-pointer rounded-xl border-2 p-3 text-lg ${chosen === x.id ? 'border-brand-500 bg-brand-50' : 'border-slate-200'}`}>
                <input type="radio" name="breathing" className="sr-only" checked={chosen === x.id} onChange={() => setChosen(x.id)} />
                <span className="font-semibold">{x.name}</span>
                <span className="block text-base text-slate-600">{x.description}</span>
              </label>
            ))}
          </fieldset>
          <Button onClick={begin}>Start breathing</Button>
          <p className="text-base text-slate-600">Sit comfortably. If you feel dizzy, stop and breathe normally.</p>
        </>
      )}
      {run && !run.done && (
        <div className="flex flex-col items-center gap-4 py-4">
          <div
            aria-hidden="true"
            className={`flex items-center justify-center rounded-full bg-brand-100 transition-all ease-in-out motion-reduce:transition-none
              ${big || hold ? 'h-56 w-56' : 'h-28 w-28'}`}
            style={{ transitionDuration: `${step.seconds}s` }}
          />
          <p className="text-4xl font-bold text-brand-800" role="status" aria-live="assertive">
            {step.label}… {run.left}
          </p>
          <p className="text-lg text-slate-600">Round {run.round} of {ex.rounds}</p>
          <Button variant="ghost" onClick={stopEarly}>Stop</Button>
        </div>
      )}
      {run?.done && (
        <div className="space-y-3" role="status">
          <p className="text-2xl font-semibold text-emerald-800">Well done. Notice how your body feels now.</p>
          <Button variant="secondary" onClick={() => setRun(null)}>Do it again</Button>
        </div>
      )}
    </div>
  );
}
