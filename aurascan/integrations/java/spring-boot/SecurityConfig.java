package com.example.portal;

import java.util.HashSet;
import java.util.List;
import java.util.Set;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.core.GrantedAuthority;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.authority.mapping.GrantedAuthoritiesMapper;
import org.springframework.security.oauth2.client.registration.ClientRegistrationRepository;
import org.springframework.security.oauth2.client.web.DefaultOAuth2AuthorizationRequestResolver;
import org.springframework.security.oauth2.client.web.OAuth2AuthorizationRequestResolver;
import org.springframework.security.oauth2.core.oidc.user.OidcUserAuthority;
import org.springframework.security.web.SecurityFilterChain;

/**
 * Spring Security 6 (Spring Boot 3): "Sign in with AuraScan".
 *
 *   Login link:            /oauth2/authorization/faceid
 *   Face step-up link:     /oauth2/authorization/faceid?step_up=1   (AuraScan then accepts ONLY a live face scan)
 *   Face-only pages:       .requestMatchers("/payroll/**").hasAuthority("FACE_VERIFIED")
 *   In controllers:        @AuthenticationPrincipal OidcUser user -> user.getClaim("external_id"), user.getEmail(), user.getClaim("amr")
 *
 * Register in AuraScan -> Developers / API -> Single sign-on with redirect URL https://YOUR-APP/login/oauth2/code/faceid
 */
@Configuration
public class SecurityConfig {

    @Bean
    SecurityFilterChain security(HttpSecurity http, ClientRegistrationRepository clients) throws Exception {
        http.authorizeHttpRequests(a -> a
                .requestMatchers("/", "/public/**").permitAll()
                .requestMatchers("/payroll/**").hasAuthority("FACE_VERIFIED")   // needs a live face scan, not a password
                .anyRequest().authenticated())
            .oauth2Login(o -> o
                .authorizationEndpoint(e -> e.authorizationRequestResolver(faceStepUp(clients)))
                .userInfoEndpoint(u -> u.userAuthoritiesMapper(faceAuthorities()))
                .defaultSuccessUrl("/dashboard"))
            .exceptionHandling(e -> e.accessDeniedHandler((req, res, ex) ->
                res.sendRedirect("/oauth2/authorization/faceid?step_up=1")))         // password session -> ask for face
            .logout(l -> l.logoutSuccessUrl("/"));
        return http.build();
    }

    /** Adds acr_values=face when the link has ?step_up=1. */
    private OAuth2AuthorizationRequestResolver faceStepUp(ClientRegistrationRepository clients) {
        var resolver = new DefaultOAuth2AuthorizationRequestResolver(clients, "/oauth2/authorization");
        resolver.setAuthorizationRequestCustomizer(c -> {
            var attrs = org.springframework.web.context.request.RequestContextHolder.getRequestAttributes();
            if (attrs instanceof org.springframework.web.context.request.ServletRequestAttributes s
                    && s.getRequest().getParameter("step_up") != null) {
                c.additionalParameters(p -> p.put("acr_values", "face"));
            }
        });
        return resolver;
    }

    /** Gives FACE_VERIFIED to sessions whose ID token says the person scanned their face (amr contains "face"). */
    private GrantedAuthoritiesMapper faceAuthorities() {
        return authorities -> {
            Set<GrantedAuthority> out = new HashSet<>(authorities);
            for (GrantedAuthority a : authorities) {
                if (a instanceof OidcUserAuthority oidc) {
                    Object amr = oidc.getIdToken().getClaim("amr");
                    if (amr instanceof List<?> l && l.contains("face")) out.add(new SimpleGrantedAuthority("FACE_VERIFIED"));
                    Object role = oidc.getIdToken().getClaim("role");
                    if (role instanceof String r && !r.isBlank()) out.add(new SimpleGrantedAuthority("ROLE_" + r.toUpperCase()));
                }
            }
            return out;
        };
    }
}
