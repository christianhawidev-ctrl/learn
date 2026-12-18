<?php

namespace FaceId\Laravel;

use RuntimeException;

class FaceIdException extends RuntimeException
{
    public function __construct(string $message = '', int $code = 0, public array $response = [])
    {
        parent::__construct($message, $code);
    }
}
