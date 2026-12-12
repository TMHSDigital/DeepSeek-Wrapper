import re
from bisect import bisect_left
from typing import Optional

_CALCULATION = re.compile(
    r'(?:=|equals|is)\s*([\d.]+\s*(?:hours|minutes|seconds|days|km|miles|meters|\w+))', re.IGNORECASE)
_ANY_CALCULATION = re.compile(r'(?:=|equals|is)\s*[\d.]+', re.IGNORECASE)


def _last_calculation_on_its_line(response: str):
    """The first calculation with no other calculation after it on the same line.

    Positions of all calculations and line ends are collected once, so each
    candidate is checked with binary searches instead of rescanning the line.
    """
    later = [m.start() for m in _ANY_CALCULATION.finditer(response)]
    line_ends = [m.start() for m in re.finditer("\n", response)] + [len(response)]
    pos = 0
    while True:
        match = _CALCULATION.search(response, pos)
        if not match:
            return None
        line_end = line_ends[bisect_left(line_ends, match.end())]
        i = bisect_left(later, match.end())
        if i == len(later) or later[i] >= line_end:
            return match
        pos = match.start() + 1

_ANSWER_LABEL = re.compile(
    r'^[ \t]*(?:final answer|answer|conclusion|result)[ \t]*:[ \t]*((?s:.*?))(?=\n[ \t]*\n|\Z)',
    re.IGNORECASE | re.MULTILINE,
)


def extract_final_answer(response: str) -> str:
    """
    Extract the final answer from a Chain of Thought reasoning response.
    
    This function attempts to identify and extract just the conclusion or final answer
    from a detailed reasoning process, looking for patterns like "Answer:", 
    or the last step in a numbered sequence.
    
    Args:
        response: The full response from the model including reasoning steps
        
    Returns:
        Just the final answer, or the original response if no clear answer could be extracted
    """
    # Check if the response is empty
    if not response or response.strip() == "":
        return response
    
    # Look for an explicit label such as "Answer:" at the start of a line, and
    # use the last one. Words that merely contain a label ("results",
    # "enthusiasm") do not count.
    answer_matches = _ANSWER_LABEL.findall(response)
    if answer_matches and answer_matches[-1].strip():
        return answer_matches[-1].strip()
    
    # Look for the last step in a step-by-step solution
    step_matches = re.findall(r'Step\s+\d+:?\s*(.*?)(?=Step\s+\d+:|$)', response, re.IGNORECASE | re.DOTALL)
    if step_matches:
        return step_matches[-1].strip()
    
    # Look for a final calculated value
    calculation_match = _last_calculation_on_its_line(response)
    if calculation_match:
        # Find the sentence containing this calculation
        sentences = re.split(r'(?<=[.!?])\s+', response)
        for sentence in reversed(sentences):
            if calculation_match.group(1) in sentence:
                return sentence.strip()
    
    # No clear answer: keep the whole response rather than guess a fragment
    return response

def process_model_response(response: str, model_name: str, extract_answer_only: bool = False) -> str:
    """
    Process a model response based on model type and user preferences.
    
    Args:
        response: The full response from the model
        model_name: The name of the model used
        extract_answer_only: Whether to extract just the final answer for reasoning models
        
    Returns:
        The processed response
    """
    if not extract_answer_only:
        return response

    # Applies to any model: callers skip it when the model already returned
    # its reasoning separately (reasoning_content), so the answer is clean.
    return extract_final_answer(response) 