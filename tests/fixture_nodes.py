"""CPU-only integration fixtures. This file is NOT part of the installed extension."""
class DFRecorderFixtureText:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"prompt": ("STRING", {"multiline": True}), "seed": ("INT", {"default": 1, "min": 0, "max": 0xffffffffffffffff})}}
    RETURN_TYPES = ("STRING",)
    FUNCTION = "build_text"
    CATEGORY = "DF Recorder validation only"

    def build_text(self, prompt, seed):
        return (prompt + " | resolved locally | seed=" + str(seed),)


class DFRecorderFixtureConsumer:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"text": ("STRING", {"forceInput": True}), "filename_prefix": ("STRING", {"default": "df-recorder-validation"})}}
    RETURN_TYPES = ("STRING",)
    FUNCTION = "consume_text"
    CATEGORY = "DF Recorder validation only"

    def consume_text(self, text, filename_prefix):
        return (filename_prefix,)


class DFRecorderFixtureFailure:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"text": ("STRING", {"default": "Expected controlled validation failure"})}}
    RETURN_TYPES = ()
    FUNCTION = "fail"
    OUTPUT_NODE = True
    CATEGORY = "DF Recorder validation only"

    def fail(self, text):
        raise RuntimeError("Expected controlled DF Render Recorder validation failure")


NODE_CLASS_MAPPINGS = {"DFRecorderFixtureText": DFRecorderFixtureText, "DFRecorderFixtureConsumer": DFRecorderFixtureConsumer, "DFRecorderFixtureFailure": DFRecorderFixtureFailure}
