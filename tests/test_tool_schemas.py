import pytest

from pydantic import ValidationError

from backend.gateway.tools.schemas import (
    FunctionDefinition,
    ToolDefinition,
    ToolConfiguration,
    ToolCall,
    ToolFunctionCall,
    ToolResultMessage,
    NamedToolChoice,
)


def make_tool(name="get_order"):

    return ToolDefinition(
        function={
            "name": name,
            "description": "Retrieve an order",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string"
                    }
                },
                "required": ["order_id"],
            },
        }
    )


def test_valid_function_definition():

    function = FunctionDefinition(
        name="get_order"
    )

    assert function.name == "get_order"


def test_default_parameters():

    function = FunctionDefinition(
        name="get_order"
    )

    assert function.parameters == {
        "type": "object",
        "properties": {},
    }


@pytest.mark.parametrize(
    "name",
    [
        "",
        "get order",
        "get.order",
        "get/order",
        "a" * 65,
        "get@order",
    ],
)
def test_invalid_function_name(name):

    with pytest.raises(ValidationError):

        FunctionDefinition(name=name)


@pytest.mark.parametrize(
    "name",
    [
        "get_order",
        "get-order",
        "GetOrder123",
        "a" * 64,
    ],
)
def test_valid_function_names(name):

    assert FunctionDefinition(
        name=name
    ).name == name


def test_tool_definition():

    tool = make_tool()

    assert tool.type == "function"

    assert tool.function.name == "get_order"


def test_invalid_tool_type():

    with pytest.raises(ValidationError):

        ToolDefinition(
            type="unknown",
            function={"name": "get_order"},
        )


def test_invalid_parameter_type():

    with pytest.raises(ValidationError):

        FunctionDefinition(
            name="get_order",
            parameters={
                "type": "array"
            },
        )


def test_invalid_properties():

    with pytest.raises(ValidationError):

        FunctionDefinition(
            name="get_order",
            parameters={
                "type": "object",
                "properties": [],
            },
        )


def test_undefined_required_parameter():

    with pytest.raises(ValidationError):

        FunctionDefinition(
            name="get_order",
            parameters={
                "type": "object",
                "properties": {},
                "required": ["order_id"],
            },
        )


def test_duplicate_required_parameter():

    with pytest.raises(ValidationError):

        FunctionDefinition(
            name="get_order",
            parameters={
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string"
                    }
                },
                "required": [
                    "order_id",
                    "order_id",
                ],
            },
        )


def test_valid_tool_call():

    call = ToolCall(
        id="call_001",
        function={
            "name": "get_order",
            "arguments": '{"order_id":"ORD-1001"}',
        },
    )

    assert call.id == "call_001"

    assert call.type == "function"


def test_parse_arguments():

    function = ToolFunctionCall(
        name="get_order",
        arguments='{"order_id":"ORD-1001"}',
    )

    assert function.parsed_arguments() == {
        "order_id": "ORD-1001"
    }


@pytest.mark.parametrize(
    "arguments",
    [
        "invalid-json",
        "[]",
        "null",
        "123",
        '{"amount":NaN}',
        '{"amount":Infinity}',
        '{"id":1,"id":2}',
    ],
)
def test_invalid_arguments(arguments):

    function = ToolFunctionCall(
        name="get_order",
        arguments=arguments,
    )

    with pytest.raises(ValueError):

        function.parsed_arguments()


def test_empty_tool_call_id():

    with pytest.raises(ValidationError):

        ToolCall(
            id="",
            function={
                "name": "get_order",
                "arguments": "{}",
            },
        )


def test_tool_result_message():

    result = ToolResultMessage(
        tool_call_id="call_001",
        content='{"status":"delivered"}',
    )

    assert result.role == "tool"

    assert result.tool_call_id == "call_001"


def test_invalid_tool_result_role():

    with pytest.raises(ValidationError):

        ToolResultMessage(
            role="assistant",
            tool_call_id="call_001",
            content="Result",
        )


def test_empty_configuration():

    config = ToolConfiguration()

    assert config.tools is None

    assert config.tool_choice is None


@pytest.mark.parametrize(
    "choice",
    ["auto", "none", "required"],
)
def test_valid_tool_choice(choice):

    config = ToolConfiguration(
        tools=[make_tool()],
        tool_choice=choice,
    )

    assert config.tool_choice == choice


def test_duplicate_tools_rejected():

    with pytest.raises(ValidationError):

        ToolConfiguration(
            tools=[
                make_tool(),
                make_tool(),
            ],
        )


def test_named_tool_choice():

    config = ToolConfiguration(
        tools=[make_tool()],
        tool_choice={
            "type": "function",
            "function": {
                "name": "get_order"
            },
        },
    )

    assert isinstance(
        config.tool_choice,
        NamedToolChoice,
    )


def test_unknown_named_tool_rejected():

    with pytest.raises(ValidationError):

        ToolConfiguration(
            tools=[make_tool()],
            tool_choice={
                "type": "function",
                "function": {
                    "name": "unknown_function"
                },
            },
        )


def test_required_without_tools_rejected():

    with pytest.raises(ValidationError):

        ToolConfiguration(
            tool_choice="required"
        )


def test_parallel_without_tools_rejected():

    with pytest.raises(ValidationError):

        ToolConfiguration(
            parallel_tool_calls=True
        )


def test_parallel_tool_calls():

    config = ToolConfiguration(
        tools=[
            make_tool("get_order"),
            make_tool("check_refund"),
        ],
        parallel_tool_calls=True,
    )

    assert config.parallel_tool_calls is True

    assert len(config.tools) == 2


def test_too_many_tools_rejected():

    tools = [
        make_tool(f"tool_{index}")
        for index in range(129)
    ]

    with pytest.raises(ValidationError):

        ToolConfiguration(tools=tools)


def test_oversized_arguments_rejected():

    with pytest.raises(ValidationError):

        ToolFunctionCall(
            name="get_order",
            arguments="x" * 65537,
        )


def test_unicode_arguments():

    function = ToolFunctionCall(
        name="get_order",
        arguments='{"message":"नमस्ते दुनिया"}',
    )

    assert function.parsed_arguments() == {
        "message": "नमस्ते दुनिया"
    }