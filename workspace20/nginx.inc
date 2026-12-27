    location ^~ /workspace/ {
        limit_req zone=tomato_console burst=20 nodelay;
        client_max_body_size 64k;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header Authorization $http_authorization;
        proxy_set_header Cookie $http_cookie;
        proxy_set_header Origin $http_origin;
        proxy_pass http://127.0.0.1:8020;
    }
