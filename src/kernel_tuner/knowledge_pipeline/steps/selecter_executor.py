import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, List, Optional, Tuple


def run_selection_batches(
    items_to_process: List[Dict[str, Any]],
    tuning_goal: str,
    batch_size: int,
    prompt_batch_size: int,
    process_batch_fn: Callable[..., Tuple[List[Dict[str, Any]], Dict[str, str]]],
    llm_json_error_type: type,
    tag_summary_text: Optional[str] = None,
    target_machine_text: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, str], List[Dict[str, Any]], int]:
    prompt_batches = [
        items_to_process[i:i + prompt_batch_size]
        for i in range(0, len(items_to_process), prompt_batch_size)
    ]

    final_kept_params: List[Dict[str, Any]] = []
    all_dropped_reasons: Dict[str, str] = {}
    failed_batches: List[Dict[str, Any]] = []

    if batch_size == 1:
        for idx, batch in enumerate(prompt_batches, start=1):
            print(f"Processing request {idx}/{len(prompt_batches)} ({len(batch)} items)...")
            try:
                kept, dropped = process_batch_fn(
                    batch,
                    tuning_goal,
                    tag_summary_text=tag_summary_text,
                    target_machine_text=target_machine_text,
                )
                final_kept_params.extend(kept)
                all_dropped_reasons.update(dropped)
                time.sleep(1)
            except llm_json_error_type as e:  # type: ignore[misc]
                failed_batches.append(
                    {
                        "request_index": idx,
                        "attempts": e.attempts,
                        "batch": e.params_batch,
                        "last_response": e.last_response,
                    }
                )
            except Exception as e:
                print(f"[Error] Request {idx} failed: {e}")
    else:
        with ThreadPoolExecutor(max_workers=batch_size) as executor:
            future_to_index = {
                executor.submit(
                    process_batch_fn,
                    batch,
                    tuning_goal,
                    tag_summary_text=tag_summary_text,
                    target_machine_text=target_machine_text,
                ): idx
                for idx, batch in enumerate(prompt_batches, start=1)
            }
            completed = 0
            for future in as_completed(future_to_index):
                completed += 1
                idx = future_to_index[future]
                try:
                    kept, dropped = future.result()
                    final_kept_params.extend(kept)
                    all_dropped_reasons.update(dropped)
                except llm_json_error_type as e:  # type: ignore[misc]
                    failed_batches.append(
                        {
                            "request_index": idx,
                            "attempts": e.attempts,
                            "batch": e.params_batch,
                            "last_response": e.last_response,
                        }
                    )
                except Exception as e:
                    print(f"[Error] Request {idx} failed: {e}")

                if completed % 10 == 0 or completed == len(prompt_batches):
                    print(f"Progress: {completed}/{len(prompt_batches)} requests finished")

    return final_kept_params, all_dropped_reasons, failed_batches, len(prompt_batches)


def enrich_search_spaces(
    items: List[Dict[str, Any]],
    tuning_goal: str,
    enrich_fn: Callable[..., Dict[str, Any]],
    tag_summary_text: Optional[str] = None,
    target_machine_text: Optional[str] = None,
) -> List[Dict[str, Any]]:
    enriched_kept_params: List[Dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        try:
            enriched = enrich_fn(
                item,
                tuning_goal,
                tag_summary_text=tag_summary_text,
                target_machine_text=target_machine_text,
            )
            enriched_kept_params.append(enriched)
        except Exception as e:
            print(f"[Warn] search_space enrich failed on item {idx}: {e}")
            enriched_kept_params.append(item)

        if idx % 20 == 0 or idx == len(items):
            print(f"Search-space progress: {idx}/{len(items)}")

    return enriched_kept_params
